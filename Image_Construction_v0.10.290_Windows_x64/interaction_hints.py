"""Mouse-only status actions rendered with Blender's native event icons."""
from .i18n import iface as _ir_iface
import bpy,math
_running=set()
_drags={}
_hints={}
_enabled=False
_native_draw=None

NAV=(('MOUSE_MMB_DRAG','Pan View'),('MOUSE_MMB_SCROLL','Zoom View'))


def draw_status(header,c):
    actions=_drags.get(c.window.as_pointer(),_hints.get(c.window.as_pointer())) if c.window else None
    if actions is None:
        if _native_draw:_native_draw(header,c)
        return
    layout=header.layout
    row=layout.row(align=True)
    for icon,label in actions:
        row.label(text=_ir_iface(label),icon=icon)
        row.separator(factor=.5)
    # Preserve Blender's reports, jobs and scene statistics.
    layout.separator_spacer()
    layout.template_reports_banner()
    layout.template_running_jobs()
    layout.separator_spacer()
    row=layout.row();row.alignment='RIGHT';row.template_status_info()


def publish(c,actions):
    _hints[c.window.as_pointer()]=actions
    c.workspace.status_text_set(draw_status)


def drag(c,text):
    # Older callers supplied a full instruction line. Only the mouse action
    # name is retained; modifiers and keyboard instructions never render.
    action=text.split('|',1)[0].strip()
    _drags[c.window.as_pointer()]=(('MOUSE_MOVE',action),('MOUSE_LMB','Release to Confirm'),('MOUSE_RMB','Cancel'))
    c.workspace.status_text_set(draw_status)


def finish(c):
    _drags.pop(c.window.as_pointer(),None)
    publish(c,None)


def marker_under_pointer(c,s,photo,x,y):
    ids={p.uid for p in s.points}
    for mark in s.observations:
        if mark.image_id==photo.uid and mark.point_id in ids:
            px,py=c.region.view2d.view_to_region((mark.x+.5)/photo.width,1-(mark.y+.5)/photo.height,clip=False)
            if 0<=px<c.region.width and 0<=py<c.region.height and math.hypot(px-x,py-y)<14:return True
    if s.floor_method=='GUIDES' and photo.uid==s.floor_guide_image:
        from .floor_guides import projected_markers
        for uid,uv in projected_markers(s).items():
            px,py=c.region.view2d.view_to_region(*uv,clip=False)
            if uid in ids and 0<=px<c.region.width and 0<=py<c.region.height and math.hypot(px-x,py-y)<14:return True
    return False


def navigation(c,event):
    config=c.window_manager.keyconfigs.user
    km=config.keymaps.get('Image') if config else None
    if km is None:return NAV if not (event.ctrl or event.shift or event.alt or event.oskey) else ()
    actions=[]
    labels={'image.view_pan':'Pan View','image.view_zoom':'Zoom View','image.view_zoom_in':'Zoom View','image.view_zoom_out':'Zoom View'}
    for item in km.keymap_items:
        if not item.active or item.idname not in labels:continue
        if not item.any and any(getattr(item,key) not in {-1,int(bool(getattr(event,key,False)))} for key in ('ctrl','shift','alt','oskey')):continue
        if item.type=='MIDDLEMOUSE':icon='MOUSE_MMB_DRAG'
        elif item.type in {'WHEELINMOUSE','WHEELOUTMOUSE','WHEELUPMOUSE','WHEELDOWNMOUSE'}:icon='MOUSE_MMB_SCROLL'
        else:continue
        action=(icon,labels[item.idname])
        if action not in actions:actions.append(action)
    return tuple(actions)


def hint(c,event):
    from . import perspective as pm,workflow
    from .projects import is_active,mode
    if not is_active(c.scene) or c.space_data.mode!='VIEW':return None
    nav=navigation(c,event)
    x,y=event.mouse_x-c.region.x,event.mouse_y-c.region.y
    left,right=workflow.canvas_bounds(c.area,c.region)
    if not left<=x<=right:return None
    if mode(c.scene)=='PERSPECTIVE':
        s=c.scene.image_construction_match
        if not s.image or c.space_data.image!=s.image or not s.show_guides:return None
        if event.alt or event.oskey:return None
        key,_=pm.gizmo_hit(s,c.region.view2d,x,y,12*c.preferences.system.ui_scale) if s.drag_target in {'ALL','ORIGIN'} else (None,None)
        if key:
            label=('Move Origin' if key=='O' else 'Move Origin '+key) if key else None
            if label and event.shift:label+=' (Fine)'
            return ((('MOUSE_LMB_DRAG',label),) if label else ())+nav
        if event.shift or event.ctrl:return None
        points=pm.handles(s)
        if s.drag_target!='ALL':points=[(k,p) for k,p in points if (k.isdigit() if s.drag_target=='GUIDES' else k=={'ORIGIN':'O','PRINCIPAL':'P'}.get(s.drag_target))]
        near=[(math.hypot(px-x,py-y),key) for key,p in points for px,py in [c.region.view2d.view_to_region(*p,clip=False)]]
        distance,key=min(near,default=(float('inf'),''))
        label=('Axis '+('A' if int(key)<4 else 'B')+' Handle') if key.isdigit() else {'O':'Origin','P':'Principal Point'}.get(key,'Handle')
        action='Resize Guideline' if s.lock_guidelines and key.isdigit() else 'Move '+label
        return ((('MOUSE_LMB_DRAG',action),) if distance<=14*c.preferences.system.ui_scale else ())+nav
    from .addon import selected,state,all_markers_locked
    s=state(c);photo,point,ob=selected(s)
    if not photo or c.space_data.image!=photo.image:return None
    if event.ctrl or event.alt or event.oskey or event.shift:return None
    from . import thumbnails
    data=thumbnails.hit(c,event.mouse_x,event.mouse_y)
    if data:
        handle=thumbnails.handle(data,x,y)
        if handle:return (('MOUSE_LMB_DRAG','Move Thumbnails' if handle=='grip' else 'Resize Thumbnails'),)
        if thumbnails.contains(data['prev'],x,y) or thumbnails.contains(data['next'],x,y):return (('MOUSE_LMB','Browse Images'),('MOUSE_MMB_SCROLL','Browse Images'))
        if any(thumbnails.contains(rect,x,y) for _,rect in data['cards']):return (('MOUSE_LMB','Select Image'),('MOUSE_LMB_DRAG','Reorder Image'),('MOUSE_MMB_SCROLL','Browse Images'))
        return (('MOUSE_MMB_SCROLL','Browse Images'),)
    select=(('MOUSE_RMB','Select Marker'),) if s.show_overlays and marker_under_pointer(c,s,photo,x,y) else ()
    if s.floor_method=='GUIDES' and all_markers_locked(s):
        from . import floor_guides
        if photo.uid!=s.floor_guide_image:return select+nav
        points,_=floor_guides.resolved(s)
        distance=min((math.dist(c.region.view2d.view_to_region(*p,clip=False),(x,y)) for p in points),default=float('inf'))
        return ((('MOUSE_LMB_DRAG','Move Floor Guide'),) if distance<=14*c.preferences.system.ui_scale else ())+select+nav
    if not s.show_overlays:return None
    u,v=c.region.view2d.region_to_view(x,y)
    action=(('MOUSE_LMB_DRAG','Place / Move Marker'),) if point and not point.locked and 0<=u<=1 and 0<=v<=1 else ()
    return action+select+nav


class IC_OT_interaction_hints(bpy.types.Operator):
    bl_idname='image_construction.interaction_hints'
    bl_label='Image Construction Interaction Hints'
    def invoke(self,c,event):
        self.window=c.window;self.pointer=c.window.as_pointer();self.workspace=None
        if self.pointer in _running:return {'CANCELLED'}
        _running.add(self.pointer);c.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}
    def modal(self,c,event):
        if not _enabled:
            _running.discard(self.pointer)
            return {'CANCELLED'}
        self.workspace=c.workspace
        if self.pointer in _drags:return {'PASS_THROUGH'}
        actions=None
        for area in c.window.screen.areas:
            if area.type!='IMAGE_EDITOR':continue
            region=next((r for r in area.regions if r.type=='WINDOW' and r.x<=event.mouse_x<r.x+r.width and r.y<=event.mouse_y<r.y+r.height),None)
            if region:
                with c.temp_override(area=area,region=region):actions=hint(c,event)
                break
        publish(c,actions)
        return {'PASS_THROUGH'}


def start():
    if not _enabled:return None
    if not bpy.app.background:
        for window in bpy.context.window_manager.windows:
            if window.as_pointer() not in _running:
                with bpy.context.temp_override(window=window):bpy.ops.image_construction.interaction_hints('INVOKE_DEFAULT')
    return .5


@bpy.app.handlers.persistent
def reload_hints(_):
    _running.clear();_drags.clear();_hints.clear()
    if _enabled and not bpy.app.timers.is_registered(start):bpy.app.timers.register(start,first_interval=.5)


def register():
    global _enabled,_native_draw
    from bl_ui.space_statusbar import STATUSBAR_HT_header
    _native_draw=STATUSBAR_HT_header.draw
    _enabled=True;bpy.utils.register_class(IC_OT_interaction_hints)
    bpy.app.handlers.load_post.append(reload_hints)
    bpy.app.timers.register(start,first_interval=.5)


def unregister():
    global _enabled
    _enabled=False
    if reload_hints in bpy.app.handlers.load_post:bpy.app.handlers.load_post.remove(reload_hints)
    if bpy.app.timers.is_registered(start):bpy.app.timers.unregister(start)
    for workspace in bpy.data.workspaces:workspace.status_text_set(None)
    from bl_ui.space_statusbar import STATUSBAR_HT_header
    if _native_draw:STATUSBAR_HT_header.draw=_native_draw
    _drags.clear();_hints.clear();_running.clear()
    bpy.utils.unregister_class(IC_OT_interaction_hints)
