"""P.Match image preparation, metadata and project-wide camera opacity."""
from .i18n import iface as _ir_iface
import bpy,json,math
from pathlib import Path
from bpy.props import StringProperty
from types import SimpleNamespace


def missing_views(scene):
    from .relink import packed_available
    return [v for v in scene.ic_match_views if not packed_available(v.image) and
            (not v.image or (v.image.source=='FILE' and (not Path(bpy.path.abspath(v.image.filepath,library=v.image.library)).is_file() or min(v.image.size)<=0)))]


def relink_views(scene,folder):
    from . import perspective as pm
    from .relink import source_filename
    from .image_actions import IMAGE_EXTENSIONS
    pm.save_view(scene)
    entries=missing_views(scene);restored=[];issues=[]
    found={}
    for path in Path(folder).rglob('*'):
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:found.setdefault(path.name.casefold(),[]).append(path)
    for view in entries:
        image=view.image
        name=source_filename(image.filepath) if image and image.filepath else view.name
        matches=found.get(name.casefold(),[])
        if len(matches)!=1:
            issues.append(view.name+(': multiple matches; choose a more specific folder.' if matches else ': not found.'));continue
        if view.source_image and view.source_image!=image:
            issues.append(view.name+': working canvas is missing; restore its packed image from a saved project.');continue
        loaded=None
        try:
            loaded=bpy.data.images.load(str(matches[0]),check_existing=False)
            if not len(loaded.pixels):raise ValueError('Image could not be decoded.')
            state=json.loads(view.state or '{}');solution=json.loads(state.get('solution') or '{}')
            expected=tuple(image.size) if image and min(image.size)>0 else (solution.get('width',0),solution.get('height',0))
            if min(expected)>0 and tuple(loaded.size)!=expected:raise ValueError(f'Image dimensions differ from original {expected}.')
            if image:
                old=image.filepath
                try:
                    image.filepath=str(matches[0]);image.reload()
                    if not len(image.pixels):raise ValueError('Image could not be reloaded.')
                except Exception:
                    image.filepath=old;raise
            else:
                view.image=loaded;loaded=None
                if view.camera:
                    for background in view.camera.data.background_images:
                        if background.image is None:background.image=view.image
            restored.append(view.name)
        except Exception as exc:issues.append(view.name+': '+str(exc))
        finally:
            if loaded and loaded.users==0:bpy.data.images.remove(loaded)
    # Refresh the active editing buffer without replacing saved guide positions.
    if 0<=scene.ic_match_index<len(scene.ic_match_views):
        pm._changing.add(scene.image_construction_match.as_pointer())
        try:scene.image_construction_match.image=scene.ic_match_views[scene.ic_match_index].image
        finally:pm._changing.discard(scene.image_construction_match.as_pointer())
        pm.changed(scene.image_construction_match,bpy.context)
    scene.image_construction_match.relink_report='\n'.join(issues)
    return restored,issues


class IC_OT_match_relink(bpy.types.Operator):
    bl_idname='image_construction.match_relink'
    bl_label='Relink Image Files'
    bl_description='Search a folder and its subfolders for the original missing images; preserve guidelines and skip ambiguous filenames or incompatible dimensions'
    bl_options={'REGISTER','UNDO'}
    directory:StringProperty(subtype='DIR_PATH')
    @classmethod
    def poll(cls,c):return bool(c.scene and missing_views(c.scene))
    def invoke(self,c,event):
        c.window_manager.fileselect_add(self);return {'RUNNING_MODAL'}
    def execute(self,c):
        if not Path(self.directory).is_dir():self.report({'ERROR'},_ir_iface('Choose an existing folder.'));return {'CANCELLED'}
        restored,issues=relink_views(c.scene,self.directory)
        from .projects import refresh_images
        refresh_images(c,c.scene)
        for window in c.window_manager.windows:
            if window.scene==c.scene:
                for area in window.screen.areas:area.tag_redraw()
        self.report({'WARNING'} if issues else {'INFO'},_ir_iface(f'Relinked {len(restored)} image(s); {len(issues)} unresolved.'))
        return {'FINISHED'}


def seed_lens(s):
    if not s.image or s.lens_metadata_checked:return
    s.lens_metadata_checked=True
    s.lens_source='No focal-length metadata; enter a known lens or use Automatic.'
    # Do not overwrite a focal length already entered in an existing project.
    if abs(s.lens-50)>1e-5:return
    try:
        from PIL import Image
        path=bpy.path.abspath(s.image.filepath,library=s.image.library)
        with Image.open(path) as image:
            exif=image.getexif();value=exif.get(41989)
            if value is None:
                try:value=exif.get_ifd(34665).get(41989)
                except (KeyError,TypeError):pass
            value=float(value or 0)
            if not 3<=value<=1000:return
            # EXIF equivalence is diagonal. The existing P.Match lens field uses
            # a horizontal 36 mm sensor, including for portrait images.
            w,h=image.size
            s.lens=value*36/math.hypot(36,24)*math.hypot(w,h)/w
            s.lens_source=f'EXIF {value:g} mm equivalent; converted to horizontal 36 mm sensor. Verify crop.'
    except (OSError,ValueError,TypeError,ImportError):pass


def update_opacity(s):
    scene=s.id_data
    cameras={v.camera for v in scene.ic_match_views if v.camera}
    if s.camera:cameras.add(s.camera)
    for obj in cameras:
        if obj.type!='CAMERA':continue
        if obj.data.users>1:obj.data=obj.data.copy()
        for bg in obj.data.background_images:bg.alpha=s.camera_image_opacity
    for window in bpy.context.window_manager.windows:
        if window.scene==scene:
            for area in window.screen.areas:area.tag_redraw()


def lock_calibrated_canvas(s):
    if s.canvas_calibrated or not s.image or min(s.image.size)<1:return
    s.canvas_width,s.canvas_height=s.image.size
    s.canvas_calibrated=True


def adopt_calibrated_canvas(scene):
    """Recognize existing projects without treating an untouched import as calibration."""
    from . import perspective as pm
    s=scene.image_construction_match
    if s.canvas_calibrated:return
    pm.save_view(scene)
    for view in scene.ic_match_views:
        if not view.image:continue
        state=json.loads(view.state)
        edited=bool(view.camera and view.camera in scene.objects[:])
        for key,default in (('guides',pm.DEFAULT_GUIDES),('guides_c',pm.DEFAULT_C),('origin',pm.DEFAULT_ORIGIN),('principal',(.5,.5))):
            values=state.get(key,default)
            edited|=len(values)==len(default) and any(abs(a-b)>1e-6 for a,b in zip(values,default))
        if edited:
            # A previously chosen common canvas remains authoritative.
            if not (s.canvas_width and s.canvas_height):s.canvas_width,s.canvas_height=view.image.size
            s.canvas_calibrated=True
            return


def fit_new_view(scene,view):
    """Fit only this new image, preserving every existing image and calibration."""
    from . import perspective as pm,image_canvas
    s=scene.image_construction_match
    if not s.canvas_calibrated or not view.image:return
    dimensions=(s.canvas_width,s.canvas_height)
    w,h=view.image.size
    if (w,h)==dimensions:return
    state=remap_state(json.loads(view.state),w,h,*dimensions)
    entry=SimpleNamespace(name=view.name,uid=view.uid,image=view.image,width=w,height=h,
        source_image=None,source_width=0,source_height=0,lens_canvas_factor=1)
    adapter=SimpleNamespace(images=[entry],observations=[],floor_guide_image='',canvas_width=0,canvas_height=0,status='')
    import time
    for _ in image_canvas.match_steps(adapter,dimensions):time.sleep(.005)
    view.source_image=view.image;view.image=entry.image;view.state=json.dumps(state)
    if scene.ic_match_loaded>=0 and scene.ic_match_views[scene.ic_match_loaded]==view:
        pm._changing.add(s.as_pointer())
        try:
            s.image=view.image
            for key,value in state.items():
                if key in pm.VIEW_FIELDS:setattr(s,key,value)
        finally:pm._changing.discard(s.as_pointer())


def target(scene,percentage=100):
    s=scene.image_construction_match
    if s.canvas_width and s.canvas_height:return s.canvas_width,s.canvas_height
    images=[v.image for v in scene.ic_match_views if v.image]
    if not images:raise ValueError('Import images first.')
    largest=max(images,key=lambda im:im.size[0]*im.size[1])
    return tuple(max(1,round(x*percentage/100)) for x in largest.size)


def pending(scene):
    if len(scene.ic_match_views)<2:return False
    size=target(scene)
    return any(v.image and tuple(v.image.size)!=size for v in scene.ic_match_views)


def remap_state(state,w,h,W,H):
    scale=min(W/w,H/h)
    def point(p):return [.5+(p[0]-.5)*w*scale/W,.5+(p[1]-.5)*h*scale/H]
    result=dict(state)
    guides=state['guides']
    result['guides']=[x for i in range(0,16,2) for x in point(guides[i:i+2])]
    if 'guides_c' in state:result['guides_c']=[x for i in range(0,8,2) for x in point(state['guides_c'][i:i+2])]
    for field in ('origin','principal','reference_end'):
        if field in state:result[field]=point(state[field])
    if state.get('reference_span',-1)>=0:result['reference_span']=state['reference_span']*w*scale/W
    result['lens_canvas_factor']=state.get('lens_canvas_factor',1)*w*scale/W
    result['origin_anchor']='';result['solution']='';result['status']='Canvas matched. Existing cameras update automatically.'
    return result


def match_steps(scene,dimensions):
    from . import perspective as pm,image_canvas
    pm.ensure_views(scene);pm.save_view(scene)
    entries=[];states=[]
    for view in scene.ic_match_views:
        if not view.image:raise ValueError('Reload missing images first.')
        w,h=view.image.size
        state=json.loads(view.state)
        states.append(remap_state(state,w,h,*dimensions))
        entries.append(SimpleNamespace(name=view.name,uid=view.uid,image=view.image,width=w,height=h,
            source_image=None,source_width=0,source_height=0,lens_canvas_factor=1))
    adapter=SimpleNamespace(images=entries,observations=[],floor_guide_image='',canvas_width=0,canvas_height=0,status='')
    yield from image_canvas.match_steps(adapter,dimensions)
    # Commit transformed guide states only after every canvas was prepared.
    for view,entry,state in zip(scene.ic_match_views,entries,states):
        if view.image!=entry.image and not view.source_image:view.source_image=view.image
        view.image=entry.image;view.state=json.dumps(state)
    s=scene.image_construction_match
    s.canvas_width,s.canvas_height=dimensions
    scene.ic_match_loaded=-1  # Avoid writing the old editing buffer over remapped data.
    pm.select_view(scene,bpy.context)
    pm.save_view(scene)


_busy=False
class IC_OT_match_canvas(bpy.types.Operator):
    bl_idname='image_construction.match_canvas'
    bl_label='Match Image Canvases'
    bl_description='Fit images proportionally to one canvas and preserve guide placement and original images'
    bl_options={'REGISTER','UNDO'}
    resolution_percentage:bpy.props.IntProperty(name='Resolution Percentage',default=100,min=1,max=100,subtype='PERCENTAGE')
    @classmethod
    def poll(cls,c):
        from .perspective import active
        return not _busy and active(c) and pending(c.scene)
    def invoke(self,c,event):
        self.resolution_percentage=100
        return c.window_manager.invoke_props_dialog(self,width=390,confirm_text='Match Images')
    def draw(self,c):
        if not c.scene.image_construction_match.canvas_width:self.layout.prop(self,'resolution_percentage',slider=True)
        w,h=target(c.scene,self.resolution_percentage)
        self.layout.label(text=_ir_iface(f'Resulting Canvas: {w} x {h}'))
        self.layout.label(text='Fit proportionally with margins; preserve originals.')
        self.layout.label(text='Existing guides and reference points follow the image.')
    def execute(self,c):
        global _busy
        self.steps=match_steps(c.scene,target(c.scene,self.resolution_percentage))
        if bpy.app.background:
            import time
            for _ in self.steps:time.sleep(.005)
            return {'FINISHED'}
        _busy=True
        self.timer=c.window_manager.event_timer_add(.04,window=c.window)
        c.window_manager.progress_begin(0,100);c.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}
    def finish(self,c):
        global _busy
        self.steps.close();_busy=False
        c.window_manager.event_timer_remove(self.timer);c.window_manager.progress_end()
        c.workspace.status_text_set(None)
        for area in c.screen.areas:area.tag_redraw()
    def cancel(self,c):self.finish(c)
    def modal(self,c,event):
        if event.type=='ESC':
            self.finish(c);self.report({'INFO'},_ir_iface('Canvas matching cancelled.'));return {'CANCELLED'}
        if event.type!='TIMER':return {'RUNNING_MODAL'}
        try:
            message,fraction=next(self.steps)
            c.workspace.status_text_set(message);c.window_manager.progress_update(fraction*100)
        except StopIteration:
            self.finish(c);self.report({'INFO'},_ir_iface('Image canvases matched.'));return {'FINISHED'}
        except Exception as exc:
            self.finish(c);self.report({'ERROR'},_ir_iface(str(exc)));return {'CANCELLED'}
        return {'RUNNING_MODAL'}


def project_cameras(scene):
    return [obj for obj in scene.objects if obj.type=='CAMERA' and obj.get('ic_perspective_camera')]


class IC_OT_match_camera_selection(bpy.types.Operator):
    bl_idname='image_construction.match_camera_selection'
    bl_label='Toggle Camera Selectability'
    bl_description='Make project cameras selectable or unselectable; guide meshes and other objects are unaffected'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,c):
        from .perspective import active
        return active(c) and bool(project_cameras(c.scene))
    def execute(self,c):
        cameras=project_cameras(c.scene)
        locked=not any(camera.hide_select for camera in cameras)
        c.scene.image_construction_match.cameras_unselectable=locked
        for camera in cameras:
            if locked:
                for layer in c.scene.view_layers:
                    if camera.name in layer.objects:camera.select_set(False,view_layer=layer)
            camera.hide_select=locked
        from .live_guides import redraw
        redraw()
        return {'FINISHED'}


class IC_PT_match_fine(bpy.types.Panel):
    bl_label='Fine-Tuning'
    bl_idname='IC_PT_match_fine'
    bl_order=10
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='Image Construction'
    @classmethod
    def poll(cls,c):
        from .perspective import active
        return active(c)
    def draw(self,c):
        s=c.scene.image_construction_match
        from .relink import draw_recovery
        draw_recovery(self.layout,c)
        from . import auto_setup
        self.layout.operator('image_construction.match_center_project',icon='PIVOT_CURSOR')
        locked=any(camera.hide_select for camera in project_cameras(c.scene))
        self.layout.operator('image_construction.match_camera_selection',text=_ir_iface('Selectable (Cameras)' if locked else 'Unselectable (Cameras)'),icon='RESTRICT_SELECT_OFF' if locked else 'RESTRICT_SELECT_ON')
        from .fine_tuning import disclosure
        display=disclosure(self.layout,s,'open_fine_display','Display')
        if display is not None:
            display.prop(s,'camera_image_opacity',slider=True)
            display.prop(c.scene.image_construction_fine,'camera_display_size',slider=True)
        from . import guide_appearance as appearance
        appearance.draw_panel(self.layout,s,compact=True)
        guides=disclosure(self.layout,s,'open_fine_guides','Perspective Guides')
        if guides is not None:
            guides.enabled=s.image is not None
            guides.prop(s,'vanishing_mode')
            guides.prop(s,'signed_a')
            guides.prop(s,'signed_b',text=_ir_iface('Up Axis' if s.vanishing_mode=='1' else 'Axis B'))
            if s.vanishing_mode=='3':guides.prop(s,'signed_c')
            if s.vanishing_mode=='1':guides.prop(s,'roll')
        origin=disclosure(self.layout,s,'open_fine_origin','Origin Position')
        if origin is not None:auto_setup.draw_translation(origin,s,show_title=False)
        scale=disclosure(self.layout,s,'open_fine_scale','Set Scale')
        if scale is not None:scale.prop(s,'reference_length',text='Reference Length')
        from .live_guides import draw_panel
        live=disclosure(self.layout,s,'open_fine_live','Live Guides')
        if live is not None:draw_panel(live,c)



def register():
    from . import pm_list
    pm_list.register()
    bpy.utils.register_class(IC_OT_match_camera_selection)
    bpy.utils.register_class(IC_OT_match_relink)
    bpy.utils.register_class(IC_OT_match_canvas)
def unregister():
    from . import pm_list
    pm_list.unregister()
    bpy.utils.unregister_class(IC_OT_match_camera_selection)
    bpy.utils.unregister_class(IC_OT_match_relink)
    bpy.utils.unregister_class(IC_OT_match_canvas)
