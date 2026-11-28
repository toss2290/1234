"""Undoable project ordering, shared by list handles and thumbnail drags."""
from .i18n import iface as _ir_iface
import bpy,json
from .thumbnails import settings
from bpy.props import StringProperty,IntProperty,BoolProperty

def move(s,kind,uid,target):
    if getattr(s,'is_pmatch',False):
        if kind!='images':return
        from .perspective import move_view
        move_view(s.scene,uid,target)
        return
    from .addon import current_solution,digest,project
    from .orientation import calibration_fingerprint,geometry_fingerprint
    items=getattr(s,kind);prop='image_index' if kind=='images' else 'point_index'
    selected=items[getattr(s,prop)].uid if items else None
    source=next((i for i,p in enumerate(items) if p.uid==uid),-1)
    if source<0:return
    target=max(0,min(len(items)-1,target))
    if source==target:return
    result=current_solution(s)
    items.move(source,target)
    setattr(s,prop,next((i for i,p in enumerate(items) if p.uid==selected),0))
    if result:
        result['fingerprint']=digest(s)
        if 'calibration_fingerprint' in result:result['calibration_fingerprint']=calibration_fingerprint(project(s))
        if 'geometry_fingerprint' in result:result['geometry_fingerprint']=geometry_fingerprint(project(s))
        s.solution=json.dumps(result,allow_nan=False)

class IR_OT_reorder(bpy.types.Operator):
    bl_idname='image_reconstruction.reorder'
    bl_label='Reorder Items'
    bl_description='Click the grip, move up or down, then click to place. Escape or right-click cancels'
    bl_options={'UNDO','BLOCKING'}
    kind:StringProperty(default='images')
    uid:StringProperty()
    thumbnails:BoolProperty(default=False)
    target:IntProperty(default=-1)
    start_x:IntProperty()
    start_y:IntProperty()
    @classmethod
    def poll(cls,c):
        from .addon import _jobs
        return c.scene is not None and not any(j['thread'].is_alive() for j in _jobs)
    def execute(self,c):
        move(settings(c.scene),self.kind,self.uid,self.target)
        c.area.tag_redraw()
        return {'FINISHED'}
    def invoke(self,c,event):
        s=settings(c.scene);items=getattr(s,self.kind)
        self.scene=c.scene;self.area=c.area
        self.before=[p.uid for p in items];self.solution=s.solution
        self.prop='image_index' if self.kind=='images' else 'point_index'
        self.selected=getattr(s,self.prop)
        if self.uid not in self.before:return {'CANCELLED'}
        self.original=self.before.index(self.uid)
        self.x=self.start_x if self.properties.is_property_set('start_x') else event.mouse_x
        self.y=self.start_y if self.properties.is_property_set('start_y') else event.mouse_y
        self.ghost=None
        if self.thumbnails:
            from .thumbnails import layout
            d=layout(c)
            if d:
                bounds=next((b for i,b in d['cards'] if s.images[i].uid==self.uid),None)
                if bounds:
                    gx,gy,gw,gh=bounds
                    self.ghost=(self.x-c.region.x-gx,self.y-c.region.y-gy,gw,gh)
        self.dragged=False;self.pending=None
        c.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}
    def finish(self,c,cancel=False):
        from .thumbnails import _ghosts
        _ghosts.pop((self.area.as_pointer(),self.scene.as_pointer()),None)
        s=settings(self.scene);items=getattr(s,self.kind)
        if cancel and getattr(s,'is_pmatch',False):
            from .perspective import reorder_views
            reorder_views(s.scene,self.before)
            s.image_index=self.selected
        elif cancel:
            for dst,uid in enumerate(self.before):
                src=next((i for i,p in enumerate(items) if p.uid==uid),-1)
                if src>=0:items.move(src,dst)
            setattr(s,self.prop,self.selected);s.solution=self.solution
        self.area.header_text_set(None);self.area.tag_redraw()
        return {'CANCELLED'} if cancel else {'FINISHED'}
    def modal(self,c,event):
        if c.scene!=self.scene or c.area!=self.area:return self.finish(c,True)
        if event.type in {'ESC','RIGHTMOUSE'} and event.value=='PRESS':return self.finish(c,True)
        if event.type in {'MOUSEMOVE','LEFTMOUSE'}:
            s=settings(c.scene)
            if abs(event.mouse_x-self.x)+abs(event.mouse_y-self.y)>6:self.dragged=True
            if self.dragged:
                target=None
                if self.thumbnails:
                    from .thumbnails import layout,scroll,_ghosts,ghost_key
                    if self.ghost:
                        dx,dy,w,h=self.ghost
                        _ghosts[ghost_key(c)]={'uid':self.uid,'rect':(event.mouse_x-c.region.x-dx,event.mouse_y-c.region.y-dy,w,h)}
                    d=layout(c)
                    if d:
                        x=event.mouse_x-c.region.x;y=event.mouse_y-c.region.y
                        vertical=d['vertical']
                        target=min(d['cards'],key=lambda pair:abs((pair[1][1]+pair[1][3]/2-y) if vertical else (pair[1][0]+pair[1][2]/2-x)))[0]
                        if event.type=='MOUSEMOVE':
                            bx,by,bw,bh=d['rect']
                            if (y<by if vertical else x>bx+bw):scroll(c,d,1)
                            elif (y>by+bh if vertical else x<bx):scroll(c,d,-1)
                else:target=self.original+round((self.y-event.mouse_y)/(20*c.preferences.system.ui_scale))
                if target is not None:
                    if self.thumbnails:move(s,self.kind,self.uid,target)
                    else:
                        self.pending=target;move(s,self.kind,self.uid,target)
                self.area.header_text_set(_ir_iface(('Release to confirm' if self.thumbnails else f'Position {self.pending+1} - Click to place')+' - Esc to cancel'))
                self.area.tag_redraw()
            if event.type=='LEFTMOUSE' and event.value==('RELEASE' if self.thumbnails else 'PRESS'):
                if not self.thumbnails and self.pending is not None:move(s,self.kind,self.uid,self.pending)
                return self.finish(c)
        return {'RUNNING_MODAL'}

class IR_OT_move_selected(bpy.types.Operator):
    bl_idname='image_reconstruction.move_selected'
    bl_label='Move Selected Item'
    bl_description='Move the selected image or marker one position up or down without changing its calibration'
    bl_options={'UNDO'}
    kind:StringProperty(default='images')
    step:IntProperty(default=-1)
    @classmethod
    def poll(cls,c):return IR_OT_reorder.poll(c)
    def execute(self,c):
        s=settings(c.scene)
        if self.kind not in {'images','points'}:return {'CANCELLED'}
        items=getattr(s,self.kind)
        index=getattr(s,'image_index' if self.kind=='images' else 'point_index')
        target=index+self.step
        if not 0<=index<len(items) or not 0<=target<len(items):return {'CANCELLED'}
        move(s,self.kind,items[index].uid,target)
        if c.area:c.area.tag_redraw()
        return {'FINISHED'}


def register():
    bpy.utils.register_class(IR_OT_reorder)
    bpy.utils.register_class(IR_OT_move_selected)

def unregister():
    bpy.utils.unregister_class(IR_OT_move_selected)
    bpy.utils.unregister_class(IR_OT_reorder)
