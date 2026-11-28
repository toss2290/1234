"""Compact P.Match image-list actions; never modify source image files."""
from .i18n import iface as _ir_iface
import bpy,json,uuid


def ready(c):
    from .perspective import active
    from .image_canvas import progress
    from .pm_images import _busy
    return active(c) and not _busy and not progress() and 0<=c.scene.ic_match_index<len(c.scene.ic_match_views)


class IC_OT_match_duplicate(bpy.types.Operator):
    bl_idname='image_construction.match_duplicate_image'
    bl_label='Duplicate Selected Image'
    bl_description='Copy this image and its perspective guides as a new view; its camera is created separately with Update Setup'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c):
        return ready(c) and len(c.scene.ic_match_views)<24 and c.scene.image_construction_match.vanishing_mode!='1'
    def execute(self,c):
        from . import perspective as pm
        scene=c.scene;pm.save_view(scene);index=scene.ic_match_index
        source=scene.ic_match_views[index]
        data=json.loads(source.state);data['solution']='';data['status']='Image duplicated. Adjust its guides as needed, then Update Setup.'
        values=(source.image,source.source_image,source.name,json.dumps(data))
        v=scene.ic_match_views.add();v.uid=uuid.uuid4().hex
        v.image,v.source_image,v.name,v.state=values
        v.camera=None
        scene.ic_match_views.move(len(scene.ic_match_views)-1,index+1)
        scene.ic_match_index=index+1
        return {'FINISHED'}


def mirrored_guides(s):
    """Reflect image coordinates and a non-reference world axis, retaining a proper camera."""
    import itertools,math
    import numpy as np
    from . import perspective as pm,origin_sync
    def uv(p):return (1-p[0],p[1])
    def points(values):return [1-v if i%2==0 else v for i,v in enumerate(values)]
    a,b=('XYZ'.index(s.axis_a),'XYZ'.index(s.axis_b))
    remaining=next(i for i in range(3) if i not in (a,b))
    ref='XYZ'.index(s.reference_axis[-1])
    reflected=remaining if remaining!=ref else a
    mirror=np.eye(3);mirror[reflected,reflected]=-1
    updates=dict(guides=points(s.guides),guides_c=points(s.guides_c),origin=uv(s.origin),
                 principal=uv(s.principal),reference_end=uv(s.reference_end),
                 origin_anchor='',solution='',roll=s.roll if reflected==a else -s.roll,
                 reverse_a=bool(s.reverse_a)^(reflected==a),reverse_b=bool(s.reverse_b)^(reflected==b),
                 reverse_c=bool(s.reverse_c)^(reflected==remaining))
    data=pm.orientation_payload(s)
    try:original=pm.solve(data)
    except ValueError:return updates
    wanted=np.diag([-1,1,1])@np.array(original['world_to_camera'])@mirror
    mirrored=dict(data,guides=updates['guides'],guides_c=updates['guides_c'],
                  origin=updates['origin'],principal=uv(data['principal']),roll=updates['roll'])
    # Vanishing directions at infinity can change canonical sign on reflection.
    # Match the actual reflected rotation instead of assuming a sign convention.
    candidates=[]
    for signs in itertools.product((-1,1),repeat=3):
        candidate=dict(mirrored,signs=list(signs[:2]),sign_c=signs[2])
        try:r=pm.solve(candidate)
        except ValueError:continue
        error=float(np.linalg.norm(np.array(r['world_to_camera'])-wanted))
        # Preserve unused C's reversible sign state in one/two-point modes.
        tie=int(s.vanishing_mode!='3' and (signs[2]<0)!=updates['reverse_c'])
        candidates.append((error,tie,signs,r))
    if not candidates:raise ValueError('Could not mirror the guide directions consistently.')
    error,_,signs,r=min(candidates,key=lambda item:(round(item[0],9),item[1]))
    if error>1e-5:raise ValueError('Could not preserve the camera orientation while flipping.')
    updates.update(reverse_a=signs[0]<0,reverse_b=signs[1]<0,reverse_c=signs[2]<0)
    # Origin Position shifts the displayed O/R. Reflect those displayed positions
    # while retaining the shared offset values and reference axis for other views.
    try:matched=pm.solve(pm.payload(s))
    except ValueError:return updates
    offset=np.array(origin_sync.offset(s))
    if np.linalg.norm(offset)>1e-10:
        r['center']=(mirror@(np.array(matched['center'])+offset)-offset).tolist()
        origin=pm.project(r,(0,0,0));end=pm.project(r,origin_sync.reference_vector(s))
        if origin is None or end is None:raise ValueError('Origin offset puts the mirrored reference behind the camera.')
        updates['origin']=origin;updates['reference_end']=end
        updates['reference_span']=math.hypot((end[0]-origin[0])*r['width'],(end[1]-origin[1])*r['height'])/r['width']
    return updates


class IC_OT_match_flip(bpy.types.Operator):
    bl_idname='image_construction.match_flip_image'
    bl_label='Flip Selected Image Horizontally'
    bl_description='Mirror a packed copy of the image together with its guides, origin and scale reference; recalculate the camera without changing other views'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c):return ready(c) and c.scene.ic_match_views[c.scene.ic_match_index].image is not None
    def execute(self,c):
        import numpy as np
        from . import perspective as pm
        scene=c.scene;s=scene.image_construction_match
        pm.save_view(scene);v=scene.ic_match_views[scene.ic_match_index];source=v.image
        w,h=source.size
        if min(w,h)<=0 or source.channels!=4:
            self.report({'ERROR'},_ir_iface('Load the original image before flipping.'));return {'CANCELLED'}
        flipped=None
        try:
            updates=mirrored_guides(s)
            pixels=np.empty(w*h*4,dtype=np.float32);source.pixels.foreach_get(pixels)
            pixels=pixels.reshape(h,w,4)[:,::-1,:].copy().reshape(-1)
            flipped=bpy.data.images.new(v.name+' (Flipped)',width=w,height=h,alpha=True,float_buffer=source.is_float)
            flipped.colorspace_settings.name=source.colorspace_settings.name;flipped.alpha_mode=source.alpha_mode
            flipped.pixels.foreach_set(pixels);flipped.update();flipped.pack()
        except Exception as error:
            if flipped:bpy.data.images.remove(flipped)
            self.report({'ERROR'},_ir_iface(str(error)));return {'CANCELLED'}
        source.use_fake_user=True
        if not v.source_image:v.source_image=source
        # Apply all reflected placements together before recalculating the camera.
        s.live_guiding=False;pm._changing.add(s.as_pointer())
        try:
            s.image=flipped
            for key,value in updates.items():setattr(s,key,value)
        finally:pm._changing.discard(s.as_pointer())
        pm.changed(s,c)
        if pm.result(s):s.status='Image and guides flipped. Camera match updated.'
        pm.save_view(scene)
        from .projects import refresh_images
        refresh_images(c,scene)
        self.report({'INFO'},_ir_iface(s.status))
        return {'FINISHED'}


def draw_list(layout,c):
    scene=c.scene;index=scene.ic_match_index;count=len(scene.ic_match_views)
    row=layout.row()
    row.template_list('IC_UL_match_views','',scene,'ic_match_views',scene,'ic_match_index',rows=3)
    controls=row.column(align=True);controls.enabled=ready(c)
    controls.operator('image_construction.match_remove_view',text='',icon='REMOVE')
    controls.operator('image_construction.match_duplicate_image',text='',icon='DUPLICATE')
    controls.operator('image_construction.match_flip_image',text='',icon='ARROW_LEFTRIGHT')
    controls.separator()
    for step,icon in ((-1,'TRIA_UP'),(1,'TRIA_DOWN')):
        button=controls.column(align=True);button.enabled=0<=index+step<count
        op=button.operator('image_reconstruction.move_selected',text='',icon=icon)
        op.kind='images';op.step=step


CLASSES=(IC_OT_match_duplicate,IC_OT_match_flip)
def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
def unregister():
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
