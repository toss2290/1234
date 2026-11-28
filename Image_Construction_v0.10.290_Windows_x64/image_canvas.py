"""Non-destructive, centre-preserving matching to a fixed project canvas."""
from .i18n import iface as _ir_iface
import math
import bpy
import threading

_active=None

def progress():return _active


def solver_metadata(entry):
    if not entry.source_width or not entry.source_height:return {}
    scale=entry.lens_canvas_factor*math.hypot(entry.width,entry.height)/math.hypot(entry.source_width,entry.source_height)
    return dict(content_width=scale*entry.source_width,content_height=scale*entry.source_height)


def dimensions(s):
    if s.canvas_width and s.canvas_height:
        return s.canvas_width,s.canvas_height
    sizes={(i.width,i.height) for i in s.images}
    return next(iter(sizes)) if len(sizes)==1 else (0,0)


def pending(s):
    if not s.images:return False
    target=dimensions(s)
    return not all((i.width,i.height)==target and i.image is not None
                   and tuple(i.image.size)==target for i in s.images)


def require_ready(s):
    if pending(s):raise ValueError('Match Image Canvases in Images before marking, solving or creating cameras.')


def establish(s):
    """Adopt homogeneous legacy/imported data without changing its pixels or marks."""
    if not s.canvas_width:
        w,h=dimensions(s)
        if w and h:s.canvas_width=w;s.canvas_height=h


def set_render(scene):
    s=scene.image_reconstruction
    require_ready(s);establish(s)
    if s.canvas_width:
        scene.render.resolution_x=s.canvas_width;scene.render.resolution_y=s.canvas_height
        scene.render.resolution_percentage=100
        scene.render.pixel_aspect_x=scene.render.pixel_aspect_y=1


def resample(src,W,H,w,h,scale,dx,dy,job):
    # Only NumPy/SciPy arrays are touched by the worker, never Blender data.
    import numpy as np
    from scipy.ndimage import affine_transform
    try:
        out=np.empty((H,W,4),dtype=np.float32)
        for y in range(0,H,128):
            if job['cancel'].is_set():return
            end=min(y+128,H)
            for channel in range(4):
                affine_transform(src[:,:,channel],np.diag([1/scale,1/scale]),
                                 offset=((y-dy)/scale,-dx/scale),output=out[y:end,:,channel],
                                 order=1,mode='nearest',prefilter=False)
            job['fraction']=end/H
        xs=(np.arange(W)-dx)/scale;ys=(np.arange(H)-dy)/scale
        out[:,(xs<-.5)|(xs>w-.5),:]=0
        out[(ys<-.5)|(ys>h-.5),:,:]=0
        job['result']=out
    except Exception as exc:job['error']=exc


def match(s):
    # Synchronous entry point retained for scripts and background tests.
    import time
    for _ in match_steps(s):time.sleep(.005)


def target_dimensions(s,percentage=100):
    if s.canvas_width and s.canvas_height:return s.canvas_width,s.canvas_height
    if not s.images:raise ValueError('Import images first.')
    largest=max(s.images,key=lambda i:(i.width*i.height,i.width,i.height))
    return tuple(max(1,int(d*percentage/100+.5)) for d in (largest.width,largest.height))


def match_steps(s,target=None):
    import numpy as np
    from scipy.ndimage import affine_transform
    if not s.images:raise ValueError('Import images first.')
    if target is None:target=target_dimensions(s)
    W,H=target
    if min(W,H)<1 or W*H>100_000_000:raise ValueError('The project canvas must be at most 100 megapixels.')
    prepared=[]
    job=None
    committed=False
    try:
        total=len(s.images)
        for index,entry in enumerate(s.images):
            label=f"Matching image {index+1} of {total}: {entry.name}"
            yield label+" — reading pixels",index/total
            w,h=entry.width,entry.height
            source=entry.image
            if not source or tuple(source.size)!=(w,h) or source.channels!=4:
                raise ValueError(f'{entry.name}: reload a supported image before matching.')
            if (w,h)==target:continue
            scale=min(W/w,H/h)
            # Pixel-centre affine map. Both principal points remain at canvas centre.
            dx=(W-1)/2-scale*(w-1)/2;dy=(H-1)/2-scale*(h-1)/2
            src=np.empty(w*h*4,dtype=np.float32);source.pixels.foreach_get(src)
            src=src.reshape(h,w,4)
            job={'cancel':threading.Event(),'fraction':0.0,'result':None,'error':None}
            worker=threading.Thread(target=resample,args=(src,W,H,w,h,scale,dx,dy,job),daemon=True)
            worker.start()
            while worker.is_alive():
                yield label+' — resizing',(index+.1+.7*job['fraction'])/total
            if job['error']:raise job['error']
            out=job['result']
            yield label+' — creating canvas',(index+.8)/total
            image=bpy.data.images.new(entry.name+' (Project Canvas)',width=W,height=H,
                                      alpha=True,float_buffer=source.is_float)
            prepared.append((entry,image,source,w,h,scale,dx,dy))
            image.colorspace_settings.name=source.colorspace_settings.name
            image.alpha_mode=source.alpha_mode
            image.pixels.foreach_set(out.ravel());image.update()
            yield label+' — packing image',(index+.9)/total
            image.pack()
            del src,out
            job=None
            yield label+' — ready',(index+1)/total
        yield 'Finishing image canvases…',1.0
        # No project records change until every image has been prepared successfully.
        for entry,image,source,w,h,scale,dx,dy in prepared:
            source.use_fake_user=True
            if entry.source_image is None:
                entry.source_image=source;entry.source_width=w;entry.source_height=h
            entry.lens_canvas_factor*=scale*math.hypot(w,h)/math.hypot(W,H)
            for ob in s.observations:
                if ob.image_id==entry.uid:ob.x=scale*ob.x+dx;ob.y=scale*ob.y+dy
            if s.floor_guide_image==entry.uid:
                pts=list(s.floor_guide_points)
                for j in range(0,len(pts),2):
                    pts[j]=(scale*(pts[j]*w-.5)+dx+.5)/W
                    pts[j+1]=(scale*(pts[j+1]*h-.5)+dy+.5)/H
                s.floor_guide_points=pts
            entry.image=image;entry.width=W;entry.height=H
        s.canvas_width=W;s.canvas_height=H
        s.status=''
        committed=True
    finally:
        if job is not None:job['cancel'].set()
        for _,image,*_ in prepared:
            if not committed and image.users==0:bpy.data.images.remove(image)


class IR_OT_match_canvas(bpy.types.Operator):
    bl_idname='image_reconstruction.match_canvas'
    bl_label='Match Image Canvases'
    bl_description='Fit images proportionally to the fixed project canvas, adding margins. Original files are preserved'
    bl_options={'REGISTER','UNDO'}

    resolution_percentage: bpy.props.IntProperty(
        name='Resolution Percentage',description='Percentage of the highest-resolution image width and height to use for the project canvas',
        default=100,min=1,max=100,subtype='PERCENTAGE',options={'SKIP_SAVE'})

    def invoke(self,c,event):
        self.resolution_percentage=100
        return c.window_manager.invoke_props_dialog(self,width=380,confirm_text='Match Images')

    def draw(self,c):
        s=c.scene.image_reconstruction
        largest=max(s.images,key=lambda i:(i.width*i.height,i.width,i.height))
        self.layout.label(text=_ir_iface(f'Highest Image Resolution: {largest.width} × {largest.height}'))
        if s.canvas_width and s.canvas_height:
            self.layout.label(text='New images will fit the existing project canvas.')
        else:
            self.layout.prop(self,'resolution_percentage',slider=True)
        w,h=target_dimensions(s,self.resolution_percentage)
        self.layout.label(text=_ir_iface(f'Resulting Canvas: {w} × {h}'))
        self.layout.label(text='Images fit proportionally. Originals are preserved.')


    @classmethod
    def poll(cls,c):
        from .addon import _jobs
        from .projects import mode
        return bool(_active is None and c.scene and mode(c.scene)=='RECONSTRUCTION' and
                    pending(c.scene.image_reconstruction) and
                    not any(j['thread'].is_alive() for j in _jobs))

    def execute(self,c):
        global _active
        from .addon import redraw
        self.scene=c.scene
        self.steps=match_steps(self.scene.image_reconstruction,target_dimensions(self.scene.image_reconstruction,self.resolution_percentage))
        self.timer=c.window_manager.event_timer_add(.04,window=c.window)
        _active={'text':'Preparing image canvases…','fraction':0.0}
        c.window_manager.progress_begin(0,100)
        c.window_manager.modal_handler_add(self)
        redraw(c)
        return {'RUNNING_MODAL'}

    def finish(self,c):
        global _active
        from .addon import redraw
        self.steps.close()
        c.window_manager.event_timer_remove(self.timer)
        c.window_manager.progress_end()
        _active=None
        redraw(c)
        bpy.app.timers.register(lambda: redraw(bpy.context),first_interval=.01)

    def cancel(self,c):
        if hasattr(self,'steps'):self.finish(c)

    def modal(self,c,event):
        from .addon import redraw,notify_error
        from .projects import refresh_images
        if event.type=='ESC':
            self.finish(c)
            self.scene.image_reconstruction.status='Canvas matching cancelled; original images preserved.'
            self.report({'INFO'},_ir_iface(self.scene.image_reconstruction.status))
            return {'CANCELLED'}
        if event.type!='TIMER':return {'RUNNING_MODAL'}
        try:
            text,fraction=next(self.steps)
            _active.update(text=text,fraction=fraction)
            c.window_manager.progress_update(fraction*100)
            redraw(c)
        except StopIteration:
            self.finish(c)
            try:
                set_render(self.scene)
                refresh_images(c,self.scene)
            except Exception as exc:
                return notify_error(self,self.scene.image_reconstruction,_ir_iface(exc))
            self.scene.image_reconstruction.status='Image canvases matched.'
            self.report({'INFO'},_ir_iface('Image canvases matched.'))
            redraw(c)
            return {'FINISHED'}
        except Exception as exc:
            self.finish(c)
            return notify_error(self,self.scene.image_reconstruction,_ir_iface(exc))
        return {'RUNNING_MODAL'}



def register():bpy.utils.register_class(IR_OT_match_canvas)
def unregister():bpy.utils.unregister_class(IR_OT_match_canvas)
