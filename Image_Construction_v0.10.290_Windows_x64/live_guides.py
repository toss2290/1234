"""Interactive P.Match overlays in a 3D camera viewport."""
from .i18n import iface as _ir_iface
import bpy,gpu,math,json
from . import origin_sync,horizon,guide_appearance as appearance
from mathutils import Vector,Matrix
from bpy_extras.view3d_utils import location_3d_to_region_2d
from gpu_extras.batch import batch_for_shader

_handler=None
_keymaps=[]


def redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type in {'VIEW_3D','IMAGE_EDITOR'}:area.tag_redraw()


def display_changed(s,c):redraw()


def valid_camera(s):
    camera=s.camera
    return bool(camera and camera.type=='CAMERA' and camera in s.id_data.objects[:] and
                camera.get('ic_perspective_camera') and len(camera.users_scene)==1)


def apply_camera(s,r,force=False):
    """Update only an existing camera; never recreate backgrounds, timelines or meshes."""
    if (not force and not s.live_guiding) or not valid_camera(s):return
    camera=s.camera
    if camera.constraints:raise ValueError('Disable camera constraints before using Live Guides.')
    if camera.data.users>1:camera.data=camera.data.copy()
    from . import perspective as pm
    rotation=Matrix(r['world_to_camera']).transposed()@Matrix.Diagonal(Vector((1,-1,-1)))
    transform=rotation.to_4x4()
    transform.translation=Vector(r['center'])+Vector(s.project_translation)+pm.floor_height_vector(s)
    base_center=transform.translation.copy()
    transform.translation+=origin_sync.manual_offset(s)
    camera.matrix_world=transform
    camera['ic_match_base_center']=list(base_center)
    data=camera.data;data.sensor_fit='HORIZONTAL';data.sensor_width=36;data.type='PERSP'
    data.lens=r['lens_mm'];data.shift_x=(r['width']/2-r['principal'][0])/r['width']
    data.shift_y=(r['principal'][1]-r['height']/2)/r['width']
    camera['ic_match_fingerprint']=r['fingerprint']
    s.status='Guiding... Camera updated.' if s.live_guiding else 'Setup linked. Camera updated automatically.'
    for layer in s.id_data.view_layers:layer.update()
    redraw()


def visible(s):return s.live_guiding or s.display_guidelines


def viewport(c):
    from . import perspective as pm
    if not pm.active(c) or not c.area or c.area.type!='VIEW_3D':return None
    s=c.scene.image_construction_match
    if not s.image or not valid_camera(s):return None
    region=c.region;rv=c.region_data
    if not region or region.type!='WINDOW' or not rv or rv.view_perspective!='CAMERA':return None
    camera=c.space_data.camera if c.space_data.use_local_camera else c.scene.camera
    if camera!=s.camera:return None
    return s,camera,region,rv


class CameraCanvas:
    def __init__(self,c,camera,region,rv):
        corners=[location_3d_to_region_2d(region,rv,camera.matrix_world@v) for v in camera.data.view_frame(scene=c.scene)]
        if any(p is None for p in corners):raise ValueError('Camera frame is not visible.')
        self.x=min(p.x for p in corners);self.y=min(p.y for p in corners)
        self.w=max(p.x for p in corners)-self.x;self.h=max(p.y for p in corners)-self.y
        if min(self.w,self.h)<1:raise ValueError('Camera frame is too small.')
    def view_to_region(self,u,v,clip=False):return self.x+u*self.w,self.y+v*self.h
    def region_to_view(self,x,y):return (x-self.x)/self.w,(y-self.y)/self.h


def draw():
    c=bpy.context;state=viewport(c)
    if not state:return
    s,camera,region,rv=state
    if not visible(s):return
    try:canvas=CameraCanvas(c,camera,region,rv)
    except ValueError:return
    from . import perspective as pm
    from .addon import contrast_lines,contrast_label
    shader=gpu.shader.from_builtin('UNIFORM_COLOR');blend=gpu.state.blend_get()
    def line(a,b,color):
        appearance.line(shader,a,b,color,s)
    values=pm.guide_values(s);points=[canvas.view_to_region(*values[i:i+2]) for i in range(0,2*pm.guide_count(s),2)]
    try:
        gpu.state.blend_set('ALPHA')
        from .guide_extensions import extensions
        old_width=gpu.state.line_width_get()
        try:
            gpu.state.line_width_set(1.0)
            for i,segment in extensions(points,(0,0,region.width,region.height)):
                color=pm.COLORS['XYZ'.index(pm.guide_axis(s,i))]
                appearance.line(shader,segment[0],segment[1],(*color[:3],.24),s,extension=True)
        finally:gpu.state.line_width_set(old_width)
        horizon.draw(s,canvas,region)
        for i in range(0,len(points),2):
            color=pm.COLORS['XYZ'.index(pm.guide_axis(s,i))]
            appearance.line(shader,points[i],points[i+1],color,s)
        try:
            origin,end=origin_sync.points(s)
            if origin is not None and end is not None:line(canvas.view_to_region(*origin),canvas.view_to_region(*end),pm.COLORS['XYZ'.index(s.reference_axis[-1])])
        except ValueError:pass
        for key,uv in pm.handles(s):
            x,y=canvas.view_to_region(*uv)
            if not (-20<x<region.width+20 and -20<y<region.height+20):continue
            color=pm.COLORS['XYZ'.index(pm.guide_axis(s,int(key)))] if key.isdigit() else (1,.85,.2,1)
            padding=appearance.handle(shader,x,y,color,key,s)
            label='ABC'[int(key)//4]+str(int(key)%4+1) if key.isdigit() else key
            contrast_label(x+padding,y+padding,color,label)
        appearance.draw_origin(shader,s,canvas)
    finally:gpu.state.blend_set(blend)


class IC_OT_live_guides(bpy.types.Operator):
    bl_idname='image_construction.live_guides'
    bl_label='Live Guides'
    bl_description='Start or finish editing perspective guides directly in the 3D camera view'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,c):
        from . import perspective as pm
        return pm.active(c) and c.area and c.area.type=='VIEW_3D' and valid_camera(c.scene.image_construction_match)
    def execute(self,c):
        from . import perspective as pm
        s=c.scene.image_construction_match
        if s.live_guiding:
            s.live_guiding=False;pm.save_view(c.scene);redraw();return {'FINISHED'}
        if s.camera.constraints:
            self.report({'ERROR'},_ir_iface('Disable camera constraints before using Live Guides.'));return {'CANCELLED'}
        c.scene.camera=s.camera
        if c.space_data.use_local_camera:c.space_data.camera=s.camera
        c.space_data.region_3d.view_perspective='CAMERA'
        s.live_guiding=True
        pm.changed(s,c);redraw()
        return {'FINISHED'}


class IC_OT_live_guide_drag(bpy.types.Operator):
    bl_idname='image_construction.live_guide_drag'
    bl_label='Adjust Live Guide'
    bl_options={'UNDO','BLOCKING'}
    @classmethod
    def poll(cls,c):
        state=viewport(c)
        return bool(state and state[0].live_guiding)
    def invoke(self,c,event):
        if event.alt or event.ctrl or event.oskey:return {'PASS_THROUGH'}
        from . import perspective as pm
        s,camera,region,rv=viewport(c)
        try:canvas=CameraCanvas(c,camera,region,rv)
        except ValueError:return {'PASS_THROUGH'}
        mouse=Vector((event.mouse_region_x,event.mouse_region_y))
        items=pm.handles(s)
        if s.drag_target!='ALL':items=[(k,p) for k,p in items if k.startswith('H') or (k.isdigit() if s.drag_target=='GUIDES' else k=={'ORIGIN':'O','REFERENCE':'R','PRINCIPAL':'P'}.get(s.drag_target))]
        candidates=[((Vector(canvas.view_to_region(*uv))-mouse).length,k,uv) for k,uv in items]
        if not candidates:return {'PASS_THROUGH'}
        distance,key,uv=min(candidates)
        if distance>appearance.hit_radius(s):return {'PASS_THROUGH'}
        self.key=key;self.scene=c.scene;self.area=c.area;self.camera=camera;self.index=c.scene.ic_match_loaded
        self.before={k:(list(getattr(s,k)) if isinstance(getattr(s,k),bpy.types.bpy_prop_array) else getattr(s,k)) for k in pm.VIEW_FIELDS}
        self.matrix=camera.matrix_world.copy();self.lens=camera.data.lens;self.shift=(camera.data.shift_x,camera.data.shift_y)
        self.fingerprint=camera.get('ic_match_fingerprint','')
        self.base_center=list(camera.get('ic_match_base_center',camera.matrix_world.translation))
        self.uv=Vector(uv);self.last_mouse=mouse;self.start_guides=pm.guide_values(s)
        c.window_manager.modal_handler_add(self)
        c.workspace.status_text_set('Drag guide | Shift: Fine | Left-click release: Confirm | Esc: Cancel')
        return {'RUNNING_MODAL'}
    def modal(self,c,event):
        from . import perspective as pm
        s=self.scene.image_construction_match
        state=viewport(c)
        if c.scene!=self.scene or c.area!=self.area or not state or self.scene.ic_match_loaded!=self.index or not s.live_guiding:
            c.workspace.status_text_set(None);return {'CANCELLED'}
        if event.type in {'ESC','RIGHTMOUSE'}:
            pm._changing.add(s.as_pointer())
            try:
                for key,value in self.before.items():setattr(s,key,value)
            finally:pm._changing.discard(s.as_pointer())
            self.camera.matrix_world=self.matrix;self.camera.data.lens=self.lens
            self.camera.data.shift_x,self.camera.data.shift_y=self.shift
            self.camera['ic_match_fingerprint']=self.fingerprint
            self.camera['ic_match_base_center']=self.base_center
            pm.save_view(self.scene);c.view_layer.update();redraw();c.workspace.status_text_set(None)
            return {'CANCELLED'}
        if event.type=='MOUSEMOVE' or event.type=='LEFTMOUSE' and event.value=='RELEASE':
            _,camera,region,rv=state
            try:canvas=CameraCanvas(c,camera,region,rv)
            except ValueError:return {'RUNNING_MODAL'}
            mouse=Vector((event.mouse_region_x,event.mouse_region_y));delta=mouse-self.last_mouse;self.last_mouse=mouse
            self.uv+=Vector((delta.x/canvas.w,delta.y/canvas.h))*(.1 if event.shift else 1)
            uv=tuple(max(-2,min(3,v)) for v in self.uv)
            if self.key.startswith('H'):
                horizon.move(s,uv)
            elif self.key.isdigit():
                i=int(self.key);values=pm.guide_values(s)
                values[2*i:2*i+2]=uv;pm.set_guide_values(s,values)
            elif self.key=='R':
                try:origin_sync.move_reference(s,uv)
                except ValueError:pass
            elif self.key=='O':
                try:origin_sync.move_origin(s,uv)
                except ValueError:pass
            else:s.principal=uv
            redraw()
            if event.type=='LEFTMOUSE':
                from .pm_images import lock_calibrated_canvas
                lock_calibrated_canvas(s)
                pm.save_view(self.scene);c.workspace.status_text_set(None);return {'FINISHED'}
        return {'RUNNING_MODAL'}


def draw_panel(layout,c):
    s=c.scene.image_construction_match
    row=layout.row();row.enabled=valid_camera(s)
    row.operator('image_construction.live_guides',text=_ir_iface('Guiding...' if s.live_guiding else 'Live Guides'),icon='TRACKING',depress=s.live_guiding)
    visibility=layout.row();visibility.enabled=not s.live_guiding
    visibility.prop(s,'guidelines_visible')
    if s.live_guiding:
        from .perspective import result
        if result(s) is None:
            from .addon import wrapped
            warning=layout.box();warning.alert=True
            wrapped(warning,'Adjust guides. Camera is holding its last valid match.',max(22,int(c.region.width/8)))


def register():
    global _handler
    if origin_sync.transformed not in bpy.app.handlers.depsgraph_update_post:bpy.app.handlers.depsgraph_update_post.append(origin_sync.transformed)
    for cls in (IC_OT_live_guides,IC_OT_live_guide_drag):bpy.utils.register_class(cls)
    _handler=bpy.types.SpaceView3D.draw_handler_add(draw,(),'WINDOW','POST_PIXEL')
    config=bpy.context.window_manager.keyconfigs.addon
    if config:
        km=config.keymaps.new(name='3D View',space_type='VIEW_3D')
        for modifiers in ({},{'shift':True}):
            item=km.keymap_items.new('image_construction.live_guide_drag','LEFTMOUSE','PRESS',head=True,**modifiers);_keymaps.append((km,item))


def unregister():
    global _handler
    if origin_sync.transformed in bpy.app.handlers.depsgraph_update_post:bpy.app.handlers.depsgraph_update_post.remove(origin_sync.transformed)
    if _handler is not None:bpy.types.SpaceView3D.draw_handler_remove(_handler,'WINDOW');_handler=None
    for km,item in _keymaps:km.keymap_items.remove(item)
    _keymaps.clear()
    for cls in (IC_OT_live_guide_drag,IC_OT_live_guides):bpy.utils.unregister_class(cls)
