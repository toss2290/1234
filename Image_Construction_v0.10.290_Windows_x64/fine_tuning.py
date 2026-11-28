"""Non-destructive, scene-local similarity transforms for generated reconstructions."""
from .i18n import iface as _ir_iface
import json, math, zlib
import bpy
from mathutils import Matrix, Vector, Euler
from bpy.props import BoolProperty, StringProperty, FloatProperty, FloatVectorProperty, EnumProperty, PointerProperty

_busy=set()
_enum_cache={}
_picker_handlers=set()

def matrix(value):return Matrix(json.loads(value)) if value else Matrix.Identity(4)
def encoded(value):return json.dumps([list(row) for row in value])
def identity(value):return max(abs(value[i][j]-(i==j)) for i in range(4) for j in range(4))<1e-7

def objects(scene):
    from .addon import generated_objects
    return generated_objects(scene)

def available(scene):
    from .projects import mode,is_active
    return bool(scene and is_active(scene) and mode(scene)=='RECONSTRUCTION' and objects(scene))

def pivot_items(self,context):
    scene=self.id_data
    points={o.get('ir_point_id'):o for o in objects(scene)}
    rows=[('WORLD','World Origin','Rotate and scale around world origin',0),('CURSOR','3D Cursor','Follow the 3D Cursor as the rotation and scale pivot',1)]
    used={0,1}
    for p in scene.image_reconstruction.points:
        if p.uid not in points:continue
        value=zlib.crc32(p.uid.encode())&0x7fffffff
        while value in used:value=(value+1)&0x7fffffff
        used.add(value);rows.append((p.uid,points[p.uid].name,'Use this reconstructed marker as pivot',value))
    key=tuple(rows)
    return _enum_cache.setdefault(key,rows)

def base(obj):return matrix(obj.get('ir_fine_base','')) if obj.get('ir_fine_base') else obj.matrix_world.copy()

def pivot(s):
    if s.pivot=='WORLD':return Vector((0,0,0))
    if s.pivot=='CURSOR':return Vector(s.cursor_pivot)
    obj=next((o for o in objects(s.id_data) if o.get('ir_point_id')==s.pivot),None)
    if obj is None:raise ValueError('The pivot marker is no longer in this reconstruction. Choose another pivot.')
    return (matrix(s.alignment)@base(obj)).translation

def controls_matrix(s):
    p=pivot(s)
    return Matrix.Translation(s.move)@Matrix.Translation(p)@Euler(s.rotate,'XYZ').to_matrix().to_4x4()@Matrix.Scale(s.scale,4)@Matrix.Translation(-p)

def apply_matrix(scene,value):
    # Capture existing installations lazily; only the generated cameras/markers participate.
    targets=objects(scene)
    for o in targets:
        if len(o.users_scene)>1 or len(o.users_collection)>1 or o.parent or o.constraints:
            raise ValueError('Fine-tuning needs unparented, unconstrained reconstruction objects that are not shared with another collection or scene.')
    for o in targets:
        if not o.get('ir_fine_base'):o['ir_fine_base']=encoded(o.matrix_world)
        o.matrix_world=value@base(o)
    scene.image_construction_fine.applied=encoded(value)

def update(self,context):
    if self.id_data.as_pointer() in _busy or self.pending:return
    try:
        apply_matrix(self.id_data,controls_matrix(self)@matrix(self.alignment));self.message=''
    except ValueError as exc:self.message=str(exc)

def commit(scene,value):
    s=scene.image_construction_fine
    apply_matrix(scene,value)
    _busy.add(scene.as_pointer())
    try:
        s.alignment=encoded(value);s.move=(0,0,0);s.rotate=(0,0,0);s.scale=1;s.message=''
    finally:_busy.discard(scene.as_pointer())

def pivot_changed(self,context):
    if self.id_data.as_pointer() in _busy:return
    # Selecting a pivot must never move the reconstruction.
    self.cursor_pivot=self.id_data.cursor.location
    if not self.pending:
        try:commit(self.id_data,matrix(self.applied))
        except ValueError as exc:self.message=str(exc)

def marker_items(self,context):
    scene=self.id_data
    by_uid={o.get('ir_point_id'):o for o in objects(scene)}
    rows=[('NONE','None','Clear the marker selection',0)];used={0}
    for p in scene.image_reconstruction.points:
        if p.uid not in by_uid:continue
        value=zlib.crc32(p.uid.encode())&0x7fffffff
        while value in used:value=(value+1)&0x7fffffff
        used.add(value);rows.append((p.uid,by_uid[p.uid].name,'Generated reconstruction marker',value))
    return _enum_cache.setdefault(tuple(rows),rows)


def choice_get(prop):
    def get(s):
        point=next((p for p in s.id_data.image_reconstruction.points if p.name==getattr(s,prop)),None)
        return next((row[3] for row in marker_items(s,None) if point and row[0]==point.uid),0)
    return get


def choice_set(prop):
    def set(s,value):
        uid=next((row[0] for row in marker_items(s,None) if row[3]==value),'NONE')
        point=next((p for p in s.id_data.image_reconstruction.points if p.uid==uid),None)
        setattr(s,prop,point.name if point else '')
    return set


def scale_selection_changed(s,context):
    if s.id_data.as_pointer() in _busy or s.pending:return
    # Switching methods or choosing a pair should not unexpectedly resize the scene.
    try:distance=(marker(s.id_data,s.scale_marker_b)-marker(s.id_data,s.scale_marker_a)).length
    except ValueError:
        s.message='';return
    if distance<1e-8:return
    _busy.add(s.id_data.as_pointer())
    try:s.target_distance=distance;s.message=''
    finally:_busy.discard(s.id_data.as_pointer())


def live_distance(s,context):
    if s.id_data.as_pointer() in _busy or s.pending or not s.open_scale_markers:return
    try:
        distance=(marker(s.id_data,s.scale_marker_b)-marker(s.id_data,s.scale_marker_a)).length
        if distance<1e-8:raise ValueError('Choose two distinct markers with different positions.')
        factor=s.target_distance/distance
        p=controls_matrix(s)@pivot(s)
        transform=Matrix.Translation(p)@Matrix.Scale(factor,4)@Matrix.Translation(-p)
        commit(s.id_data,transform@matrix(s.applied))
    except ValueError as exc:s.message=str(exc)


def axis_pair_changed(s,context):
    if s.id_data.as_pointer() in _busy:return
    _busy.add(s.id_data.as_pointer())
    try:s.axis_angle=0;s.axis_angle_applied=0
    finally:_busy.discard(s.id_data.as_pointer())


def live_axis_angle(s,context):
    if s.id_data.as_pointer() in _busy or s.pending:return
    try:
        a=marker(s.id_data,s.marker_a);b=marker(s.id_data,s.marker_b)
        direction=b-a
        if direction.length<1e-8:raise ValueError('Choose two distinct markers with different positions.')
        delta=s.axis_angle-s.axis_angle_applied
        transform=around(a,Matrix.Rotation(delta,3,direction.normalized()))
        commit(s.id_data,transform@matrix(s.applied))
        s.axis_angle_applied=s.axis_angle
    except ValueError as exc:s.message=str(exc)


# Stable enum values preserve saved axis selections as the floor plane changes.
_plane_axis_items={normal:[(a,a,'Positive '+a,i) for i,a in enumerate('XYZ') if a!=normal] for normal in 'XYZ'}

def plane_axis_items(s,context):return _plane_axis_items[s.floor_axis]

def plane_axis_get(s):
    axis=s.axis if s.axis!=s.floor_axis else next(a for a in 'XYZ' if a!=s.floor_axis)
    return 'XYZ'.index(axis)

def plane_axis_set(s,value):s.axis='XYZ'[value]

def floor_axis_changed(s,context):
    if s.axis==s.floor_axis:s.axis=next(a for a in 'XYZ' if a!=s.floor_axis)


def update_image_opacity(self,context):
    scene=self.id_data
    for obj in objects(scene):
        if obj.type!='CAMERA':continue
        # Do not change another camera that happens to share this datablock.
        if obj.data.users>1:obj.data=obj.data.copy()
        for background in obj.data.background_images:
            background.alpha=self.image_opacity
    for window in bpy.context.window_manager.windows:
        if window.scene==scene:
            for area in window.screen.areas:
                if area.type=='VIEW_3D':area.tag_redraw()


def update_camera_display_size(self,context):
    scene=self.id_data
    from .projects import mode
    if mode(scene)=='PERSPECTIVE':
        cameras={v.camera for v in scene.ic_match_views if v.camera}
    else:
        from .addon import generated_objects
        cameras={obj for obj in generated_objects(scene) if obj.type=='CAMERA'}
    for obj in cameras:
        if obj not in scene.objects[:] or obj.type!='CAMERA':continue
        if obj.data.users>1:obj.data=obj.data.copy()
        obj.data.display_size=self.camera_display_size
    for window in bpy.context.window_manager.windows:
        if window.scene==scene:
            for area in window.screen.areas:area.tag_redraw()


def update_marker_type(self,context):
    from .addon import generated_objects
    for obj in generated_objects(self.id_data):
        if obj.type=='EMPTY' and obj.get('ir_point_id'):
            obj.empty_display_type=self.marker_type
    for window in bpy.context.window_manager.windows:
        if window.scene==self.id_data:
            for area in window.screen.areas:area.tag_redraw()


def update_marker_display_size(self,context):
    from .addon import generated_objects
    for obj in generated_objects(self.id_data):
        if obj.type!='EMPTY' or not obj.get('ir_point_id'):continue
        if 'ir_marker_base_size' not in obj:obj['ir_marker_base_size']=obj.empty_display_size
        obj.empty_display_size=obj['ir_marker_base_size']*self.marker_display_size
    for window in bpy.context.window_manager.windows:
        if window.scene==self.id_data:
            for area in window.screen.areas:area.tag_redraw()


def update_marker_xray(self,context):
    from .addon import generated_objects
    for obj in generated_objects(self.id_data):
        if obj.type=='EMPTY' and obj.get('ir_point_id'):obj.show_in_front=self.marker_xray
    for window in bpy.context.window_manager.windows:
        if window.scene==self.id_data:
            for area in window.screen.areas:area.tag_redraw()


class ICFineSettings(bpy.types.PropertyGroup):
    open_display:BoolProperty(name='Display',default=False)
    open_move_rotate:BoolProperty(name='Move & Rotate',default=False)
    open_scale:BoolProperty(name='Scale',default=False)
    open_cleanup:BoolProperty(default=False)
    marker_type:EnumProperty(name='Marker Type',items=[('PLAIN_AXES','Plain Axes','Display project markers as axis crosses'),('SPHERE','Sphere','Display project markers as spheres')],default='PLAIN_AXES',update=update_marker_type)
    marker_display_size:FloatProperty(name='Marker Display Size',description='Scale the viewport display of all project marker empties; 1 restores their original size without moving markers',default=1,min=.01,soft_max=5,update=update_marker_display_size)
    marker_xray:BoolProperty(name='Marker X-Ray',description='Show all reconstruction markers through mesh surfaces',default=False,update=update_marker_xray)
    camera_display_size:FloatProperty(name='Camera Display Size',description='Viewport size of all project camera outlines; does not change camera placement or lens',default=1,min=.001,soft_max=5,update=update_camera_display_size)
    image_opacity:FloatProperty(name='Image Opacity',description='Opacity of reference images in all reconstruction cameras in this project',default=.65,min=0,max=1,subtype='FACTOR',update=update_image_opacity)
    pivot:EnumProperty(name='Pivot',items=pivot_items,update=pivot_changed)
    cursor_pivot:FloatVectorProperty(size=3,options={'HIDDEN'})
    move:FloatVectorProperty(name='Move',size=3,subtype='TRANSLATION',unit='LENGTH',update=update)
    rotate:FloatVectorProperty(name='Rotate',size=3,subtype='EULER',unit='ROTATION',update=update)
    scale:FloatProperty(name='Uniform Scale',default=1,min=.0001,soft_max=10,update=update)
    alignment:StringProperty(options={'HIDDEN'})
    applied:StringProperty(options={'HIDDEN'})
    previous:StringProperty(options={'HIDDEN'})
    pending:BoolProperty(default=False,options={'HIDDEN'})
    message:StringProperty(options={'HIDDEN'})
    marker_a:StringProperty(name='First Marker',update=axis_pair_changed)
    marker_a_choice:EnumProperty(name='First Marker',items=marker_items,get=choice_get('marker_a'),set=choice_set('marker_a'))
    marker_b:StringProperty(name='Second Marker',update=axis_pair_changed)
    marker_b_choice:EnumProperty(name='Second Marker',items=marker_items,get=choice_get('marker_b'),set=choice_set('marker_b'))
    floor_fields_independent:BoolProperty(default=False,options={'HIDDEN'})
    floor_marker_a:StringProperty(name='First Marker')
    floor_marker_a_choice:EnumProperty(name='First Marker',items=marker_items,get=choice_get('floor_marker_a'),set=choice_set('floor_marker_a'))
    floor_marker_b:StringProperty(name='Second Marker')
    floor_marker_b_choice:EnumProperty(name='Second Marker',items=marker_items,get=choice_get('floor_marker_b'),set=choice_set('floor_marker_b'))
    floor_marker_c:StringProperty(name='Third Marker')
    floor_marker_c_choice:EnumProperty(name='Third Marker',items=marker_items,get=choice_get('floor_marker_c'),set=choice_set('floor_marker_c'))
    marker_c:StringProperty(name='Third Marker')
    marker_c_choice:EnumProperty(name='Third Marker',items=marker_items,get=choice_get('marker_c'),set=choice_set('marker_c'))
    axis:EnumProperty(name='Target Axis',items=[(a,a,'Positive '+a) for a in 'XYZ'],default='X')
    floor_axis:EnumProperty(name='Floor Perpendicular Axis',items=[(a,a,'Positive '+a) for a in 'XYZ'],default='Z')
    plane_axis:EnumProperty(name='Target Axis',items=plane_axis_items,get=plane_axis_get,set=plane_axis_set)
    axis_angle:FloatProperty(name='Angle',subtype='ANGLE',unit='ROTATION',default=0,update=live_axis_angle,description='Rotate live around the line from First Marker to Second Marker')
    axis_angle_applied:FloatProperty(default=0,options={'HIDDEN'})
    angle:FloatProperty(name='Angle',subtype='ANGLE',unit='ROTATION',default=0)
    reverse_floor:BoolProperty(name='Reverse Floor Normal',default=False)
    open_scale_markers:BoolProperty(name='Scale By Two Markers',description='Use a known distance between markers instead of the Uniform Scale control; switching preserves existing adjustments',default=False,update=scale_selection_changed)
    scale_marker_a:StringProperty(name='First Marker',update=scale_selection_changed)
    scale_marker_a_choice:EnumProperty(name='First Marker',items=marker_items,get=choice_get('scale_marker_a'),set=choice_set('scale_marker_a'))
    scale_marker_b:StringProperty(name='Second Marker',update=scale_selection_changed)
    scale_marker_b_choice:EnumProperty(name='Second Marker',items=marker_items,get=choice_get('scale_marker_b'),set=choice_set('scale_marker_b'))
    target_distance:FloatProperty(name='Desired Distance',default=1,min=.000001,unit='LENGTH',subtype='DISTANCE',description='Live distance between the two generated markers in scene units',update=live_distance)
    open_axis:BoolProperty(name='Align Axis',default=False)
    open_floor:BoolProperty(name='Align Floor',default=False)
    open_rotation:BoolProperty(name='Rotate Around Marker Axis',default=False)

def snapshot(scene):
    s=scene.image_construction_fine
    if s.pending:return s.previous
    if identity(matrix(s.applied)):return ''
    return json.dumps(dict(move=list(s.move),rotate=list(s.rotate),scale=s.scale,pivot=s.pivot,cursor_pivot=list(s.cursor_pivot),alignment=s.alignment,axis_angle=s.axis_angle,axis_angle_applied=s.axis_angle_applied))

def rebuilt(scene,created,previous):
    s=scene.image_construction_fine
    _busy.add(scene.as_pointer())
    try:
        for o in created:o['ir_fine_base']=encoded(o.matrix_world)
        s.alignment='';s.applied='';s.move=(0,0,0);s.rotate=(0,0,0);s.scale=1
        s.previous=previous;s.pending=bool(previous);s.message='';s.axis_angle=0;s.axis_angle_applied=0
    finally:_busy.discard(scene.as_pointer())

def marker(scene,name):
    p=next((p for p in scene.image_reconstruction.points if p.name==name),None)
    obj=next((o for o in objects(scene) if p and o.get('ir_point_id')==p.uid),None)
    if obj is None:raise ValueError('Choose markers present in the generated reconstruction.')
    return obj.matrix_world.translation.copy()

def around(p,rotation):return Matrix.Translation(p)@rotation.to_4x4()@Matrix.Translation(-p)

class IC_OT_fine_action(bpy.types.Operator):
    bl_idname='image_construction.fine_action'
    bl_label='Fine-Tune Reconstruction'
    bl_options={'REGISTER','UNDO'}
    action:EnumProperty(items=[(k,label,'') for k,label in [('RESET','Reset Fine-Tuning'),('PREVIOUS','Apply Previous'),('SCALE','Apply Scale'),('SWAP','Swap Axis Markers'),('AXIS','Align Axis'),('FLOOR','Align Floor'),('LINE','Rotate Around Marker Axis'),('FLIP_FLOOR','Flip Floor Direction')]])
    @classmethod
    def description(cls,context,properties):
        if properties.action=='FLIP_FLOOR':return 'Flip the floor normal by rotating 180 degrees around the fine-tuning in-plane axis at the selected pivot'
        if properties.action=='AXIS':return 'Align in 3D without floor markers, or within the floor plane when three floor markers are assigned'
        if properties.action=='SWAP':return 'Swap First and Second Marker to reverse the direction used by Align Axis'
        return 'Apply the selected fine-tuning action to the generated reconstruction'
    @classmethod
    def poll(cls,c):return available(c.scene)
    def invoke(self,c,event):
        if self.action=='RESET':
            return c.window_manager.invoke_confirm(self,event,title='Reset Fine-Tuning?',message='Clear all fine-tuning adjustments and restore the latest reconstruction placement?',confirm_text='Reset Fine-Tuning',icon='QUESTION')
        return self.execute(c)
    def execute(self,c):
        scene=c.scene;s=scene.image_construction_fine
        try:
            if self.action=='RESET':
                commit(scene,Matrix.Identity(4));axis_pair_changed(s,c);s.pending=False;s.previous='';return {'FINISHED'}
            if self.action=='PREVIOUS':
                if not s.pending:return {'CANCELLED'}
                saved=json.loads(s.previous)
                _busy.add(scene.as_pointer())
                try:
                    for key,value in saved.items():setattr(s,key,value)
                finally:_busy.discard(scene.as_pointer())
                apply_matrix(scene,controls_matrix(s)@matrix(s.alignment))
                s.pending=False;s.previous='';s.message='';return {'FINISHED'}
            if s.pending:raise ValueError('Choose Apply Previous or Reset To Defaults first.')
            if self.action=='FLIP_FLOOR':
                axis=s.axis if s.axis!=s.floor_axis else next(a for a in 'XYZ' if a!=s.floor_axis)
                p=pivot(s) if s.pivot in {'WORLD','CURSOR'} else controls_matrix(s)@pivot(s)
                transform=around(p,Matrix.Rotation(math.pi,3,axis))
                commit(scene,transform@matrix(s.applied))
                return {'FINISHED'}
            if self.action=='SWAP':
                s.marker_a,s.marker_b=s.marker_b,s.marker_a
                return {'FINISHED'}
            if self.action=='SCALE':
                if not s.open_scale_markers:raise ValueError('Enable Scale By Two Markers first.')
                a=marker(scene,s.scale_marker_a);b=marker(scene,s.scale_marker_b)
                distance=(b-a).length
                if distance<1e-8:raise ValueError('Choose two distinct markers with different positions.')
                factor=s.target_distance/distance
                p=controls_matrix(s)@pivot(s)
                transform=Matrix.Translation(p)@Matrix.Scale(factor,4)@Matrix.Translation(-p)
                commit(scene,transform@matrix(s.applied))
                return {'FINISHED'}
            first=s.floor_marker_a if self.action=='FLOOR' else s.marker_a
            second=s.floor_marker_b if self.action=='FLOOR' else s.marker_b
            a=marker(scene,first);b=marker(scene,second);direction=b-a
            if direction.length<1e-8:raise ValueError('Choose two distinct markers with different positions.')
            if self.action=='AXIS':
                target=Vector(tuple(float(i=='XYZ'.index(s.axis)) for i in range(3)))
                floor_names=(s.floor_marker_a,s.floor_marker_b,s.floor_marker_c)
                count=sum(bool(name) for name in floor_names)
                if count not in (0,3):raise ValueError('Complete all three floor markers or clear them to align without a floor.')
                p=controls_matrix(s)@pivot(s)
                if count==0:
                    rotation=direction.normalized().rotation_difference(target).to_matrix()
                    transform=around(p,rotation)
                    aligned=transform@a
                    transform=Matrix.Translation(target*aligned.dot(target)-aligned)@transform
                else:
                    if s.axis==s.floor_axis:raise ValueError('Alignment axis cannot match the floor perpendicular axis.')
                    f1,f2,f3=(marker(scene,name) for name in floor_names)
                    e1=f2-f1;e2=f3-f1
                    if e1.cross(e2).length<=1e-8*max(1,e1.length*e2.length):raise ValueError('Choose three distinct, non-collinear floor markers.')
                    normal=Vector(tuple(float(i=='XYZ'.index(s.floor_axis)) for i in range(3)))
                    projected=direction-normal*direction.dot(normal)
                    if projected.length<=1e-8*max(1,direction.length):raise ValueError('Choose markers with different positions when viewed perpendicular to the floor.')
                    projected.normalize()
                    angle=math.atan2(normal.dot(projected.cross(target)),projected.dot(target))
                    rotation=Matrix.Rotation(angle,3,normal)
                    transform=around(p,rotation)
                    # Shift sideways only; retain all heights and the along-axis position.
                    side=normal.cross(target)
                    aligned=transform@a
                    transform=Matrix.Translation(-side*aligned.dot(side))@transform
            elif self.action=='LINE':
                transform=around(a,Matrix.Rotation(s.angle,3,direction.normalized()))
            else:
                third=marker(scene,s.floor_marker_c);normal=direction.cross(third-a)
                if normal.length<=1e-8*max(1,direction.length*(third-a).length):raise ValueError('Choose three distinct, non-collinear markers.')
                target=Vector(tuple(float(i=='XYZ'.index(s.floor_axis)) for i in range(3)))
                normal.normalize()
                if s.reverse_floor:normal=-normal
                rotation=normal.rotation_difference(target).to_matrix()
                center=(a+b+third)/3
                # Align the plane and move it onto coordinate zero along the normal only.
                transform=around(center,rotation)
                transform=Matrix.Translation(-target*center.dot(target))@transform
            commit(scene,transform@matrix(s.applied))
            return {'FINISHED'}
        except ValueError as exc:
            message=str(exc)
            s.message=''
            if bpy.app.background:
                self.report({'ERROR'},_ir_iface(message))
            else:
                def draw_warning(popup,context):
                    from .addon import wrapped
                    row=popup.layout.column();row.alert=True
                    wrapped(row,message,48)
                c.window_manager.popup_menu(draw_warning,title='Cannot Apply Adjustment',icon='ERROR')
            return {'CANCELLED'}

def pick_marker(context,area,x,y):
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    region=next((r for r in area.regions if r.type=='WINDOW'),None)
    if region is None:return None
    if not (region.x<=x<region.x+region.width and region.y<=y<region.y+region.height):return None
    if any(r.type in {'UI','TOOLS','HEADER','TOOL_HEADER'} and r.width>1 and r.x<=x<r.x+r.width and r.y<=y<r.y+r.height for r in area.regions):return None
    mouse=Vector((x-region.x,y-region.y));best=None;distance=16*context.preferences.system.ui_scale
    points={p.uid:p for p in context.scene.image_reconstruction.points}
    for obj in objects(context.scene):
        uid=obj.get('ir_point_id')
        if uid not in points or not obj.visible_get(view_layer=context.view_layer):continue
        pos=location_3d_to_region_2d(region,area.spaces.active.region_3d,obj.matrix_world.translation)
        if pos is None:continue
        d=(pos-mouse).length
        if d<distance:distance=d;best=points[uid]
    return best


class IC_OT_pick_marker(bpy.types.Operator):
    bl_idname='image_construction.pick_marker'
    bl_label='Pick Reconstruction Marker'
    bl_description='Click a generated marker in the viewport, including selection-locked markers; Escape or right-click cancels'
    bl_options={'UNDO','BLOCKING'}
    target:EnumProperty(items=[(k,k,'') for k in ('pivot','marker_a','marker_b','marker_c','scale_marker_a','scale_marker_b','floor_marker_a','floor_marker_b','floor_marker_c')])
    @classmethod
    def poll(cls,c):
        return bool(c.area and c.area.type=='VIEW_3D' and available(c.scene) and not c.scene.image_construction_fine.pending)
    def draw_hint(self):
        import blf,gpu
        from gpu_extras.batch import batch_for_shader
        c=bpy.context
        if c.area!=self.area or c.scene!=self.scene or c.region.type!='WINDOW':return
        point=pick_marker(c,self.area,*self.mouse)
        if point is None:return
        obj=next((o for o in objects(c.scene) if o.get('ir_point_id')==point.uid),None)
        if obj is None:return
        scale=c.preferences.system.ui_scale;pad=7*scale
        blf.size(0,12*scale)
        text=obj.name
        limit=max(30,c.region.width-4*pad)
        while len(text)>4 and blf.dimensions(0,text)[0]>limit:text=text[:-4]+'...'
        width=blf.dimensions(0,text)[0]+2*pad;height=26*scale
        x=self.mouse[0]-c.region.x+18*scale;y=self.mouse[1]-c.region.y-32*scale
        x=max(pad,min(x,c.region.width-width-pad));y=max(pad,min(y,c.region.height-height-pad))
        # Rounded, high-contrast label follows the cursor without covering the pick point.
        radius=4*scale;vertices=[]
        for cx,cy,start in [(x+radius,y+radius,math.pi),(x+width-radius,y+radius,1.5*math.pi),(x+width-radius,y+height-radius,0),(x+radius,y+height-radius,.5*math.pi)]:
            for i in range(7):
                a=start+i*math.pi/12;vertices.append((cx+radius*math.cos(a),cy+radius*math.sin(a)))
        shader=gpu.shader.from_builtin('UNIFORM_COLOR');blend=gpu.state.blend_get()
        try:
            gpu.state.blend_set('ALPHA');shader.bind();shader.uniform_float('color',(.025,.025,.025,.94))
            batch_for_shader(shader,'TRI_FAN',{'pos':vertices}).draw(shader)
            blf.color(0,1,1,1,1);blf.position(0,x+pad,y+8*scale,0);blf.draw(0,text)
        finally:gpu.state.blend_set(blend)
    def invoke(self,c,event):
        self.area=c.area;self.scene=c.scene;self.window=c.window
        self.mouse=(event.mouse_x,event.mouse_y)
        self.hint=bpy.types.SpaceView3D.draw_handler_add(self.draw_hint,(),'WINDOW','POST_PIXEL')
        _picker_handlers.add(self.hint)
        self.window.cursor_modal_set('EYEDROPPER')
        self.area.header_text_set(_ir_iface('Pick a reconstruction marker | Escape / Right-click: Cancel'))
        c.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}
    def finish(self,c,cancel=False):
        if self.hint in _picker_handlers:
            bpy.types.SpaceView3D.draw_handler_remove(self.hint,'WINDOW');_picker_handlers.discard(self.hint)
        self.window.cursor_modal_restore()
        self.area.header_text_set(None);self.area.tag_redraw()
        return {'CANCELLED'} if cancel else {'FINISHED'}
    def modal(self,c,event):
        if c.scene!=self.scene or c.area!=self.area or self.area.type!='VIEW_3D' or self.scene.image_construction_fine.pending:
            return self.finish(c,True)
        if event.type in {'ESC','RIGHTMOUSE'} and event.value=='PRESS':return self.finish(c,True)
        if event.type in {'MOUSEMOVE','LEFTMOUSE'}:
            self.mouse=(event.mouse_x,event.mouse_y);self.area.tag_redraw()
            point=pick_marker(c,self.area,event.mouse_x,event.mouse_y)
            self.area.header_text_set(_ir_iface(('Pick: '+next(o.name for o in objects(c.scene) if o.get('ir_point_id')==point.uid) if point else 'Pick a reconstruction marker')+' | Escape / Right-click: Cancel'))
            if event.type=='LEFTMOUSE' and event.value=='PRESS':
                if point is None:return {'RUNNING_MODAL'}
                setattr(self.scene.image_construction_fine,self.target,point.uid if self.target=='pivot' else point.name)
                return self.finish(c)
        if event.type in {'MIDDLEMOUSE','WHEELUPMOUSE','WHEELDOWNMOUSE','TRACKPADPAN','TRACKPADZOOM'}:return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


class IC_OT_clear_marker(bpy.types.Operator):
    bl_idname='image_construction.clear_marker'
    bl_label='Clear Marker Selection'
    bl_description='Clear this marker selection without moving the reconstruction'
    bl_options={'REGISTER','UNDO'}
    target:EnumProperty(items=[(p,p,'') for p in ('pivot','marker_a','marker_b','marker_c','floor_marker_a','floor_marker_b','floor_marker_c','scale_marker_a','scale_marker_b')])
    @classmethod
    def poll(cls,c):return available(c.scene) and not c.scene.image_construction_fine.pending
    def execute(self,c):
        s=c.scene.image_construction_fine
        if self.target=='pivot':s.pivot='WORLD'
        else:setattr(s,self.target,'')
        return {'FINISHED'}


def marker_field(layout,context,s,prop):
    row=layout.row(align=True)
    if prop=='pivot':row.prop(s,prop)
    else:row.prop(s,prop+'_choice')
    selected=s.pivot not in {'WORLD','CURSOR'} if prop=='pivot' else bool(getattr(s,prop))
    if selected:row.operator('image_construction.clear_marker',text='',icon='X').target=prop
    row.operator('image_construction.pick_marker',text='',icon='EYEDROPPER').target=prop


def disclosure(layout,s,prop,title):
    row=layout.row();row.alignment='LEFT'
    row.prop(s,prop,text=_ir_iface(title),icon='TRIA_DOWN' if getattr(s,prop) else 'TRIA_RIGHT',emboss=False)
    return layout.column() if getattr(s,prop) else None

class IC_PT_fine(bpy.types.Panel):
    bl_label='Fine-Tuning'
    bl_idname='IC_PT_fine'
    bl_order=10
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='Image Construction'
    @classmethod
    def poll(cls,c):
        from .perspective import active
        return available(c.scene) or active(c)
    def draw(self,c):
        from .perspective import active
        if active(c):
            from .pm_images import IC_PT_match_fine
            IC_PT_match_fine.draw(self,c)
            return
        s=c.scene.image_construction_fine;layout=self.layout
        from .relink import draw_recovery
        draw_recovery(layout,c)
        from .addon import generated_objects,editing_locked
        locked=editing_locked(generated_objects(c.scene))
        layout.operator('image_reconstruction.toggle_editing',text=_ir_iface('Unlock 3D Viewport Editing' if locked else 'Lock 3D Viewport Editing'),icon='UNLOCKED' if locked else 'LOCKED')
        flip=layout.row();flip.enabled=not s.pending
        flip.operator('image_construction.fine_action',text='Flip Floor Direction',icon='FILE_REFRESH').action='FLIP_FLOOR'
        display=disclosure(layout,s,'open_display','Display')
        if display is not None:
            display.prop(s,'image_opacity',text='Image Opacity',slider=True)
            display.prop(s,'camera_display_size',slider=True)
            display.label(text='Marker Display Type')
            display.row(align=True).prop(s,'marker_type',expand=True)
            display.prop(s,'marker_display_size',slider=True)
            display.prop(s,'marker_xray')
            display.label(text='Hide Viewport Clutter')
            modes=display.column(align=True)
            row=modes.row(align=True)
            row.prop_enum(c.scene,'ic_viewport_clutter','NONE')
            row.prop_enum(c.scene,'ic_viewport_clutter','ALL')
            row=modes.row(align=True)
            row.prop_enum(c.scene,'ic_viewport_clutter','CAMERAS')
            row.prop_enum(c.scene,'ic_viewport_clutter','FLOOR')
        if s.pending:
            box=layout.box();box.alert=True
            box.label(text='Reconstruction Updated',icon='INFO')
            from .addon import wrapped
            wrapped(box,'Apply your previous adjustments or keep the updated placement.',max(24,int(c.region.width/7.4)-4))
            row=layout.row(align=True)
            row.operator('image_construction.fine_action',text='Apply Previous').action='PREVIOUS'
            row.operator('image_construction.fine_action',text='Reset To Defaults').action='RESET'
        if s.message:
            box=layout.box();box.alert=True
            from .addon import wrapped
            wrapped(box,s.message,max(24,int(c.region.width/7.4)-4))
        body=layout.column();body.enabled=not s.pending
        transforms=disclosure(body,s,'open_move_rotate','Move & Rotate')
        if transforms is not None:
            marker_field(transforms,c,s,'pivot')
            transforms.prop(s,'move');transforms.prop(s,'rotate')
        scale_group=disclosure(body,s,'open_scale','Scale')
        if scale_group is not None:
            uniform=scale_group.row();uniform.enabled=not s.open_scale_markers
            uniform.prop(s,'scale')
            scale_group.prop(s,'open_scale_markers')
            scaling=scale_group.column();scaling.enabled=s.open_scale_markers
            marker_field(scaling,c,s,'scale_marker_a')
            marker_field(scaling,c,s,'scale_marker_b')
            valid=False
            try:
                distance=(marker(c.scene,s.scale_marker_b)-marker(c.scene,s.scale_marker_a)).length
                valid=distance>=1e-8
            except ValueError:pass
            distance_row=scaling.row();distance_row.enabled=valid
            distance_row.prop(s,'target_distance')
        for key,title,action in [('open_axis','Align Axis','AXIS')]:
            col=disclosure(body,s,key,title)
            if col is None:continue
            if action=='AXIS':
                pair=col.row(align=True)
                fields=pair.column(align=True)
                marker_field(fields,c,s,'marker_a')
                marker_field(fields,c,s,'marker_b')
                swap=pair.column(align=True);swap.ui_units_x=1.2
                swap.separator(factor=.5)
                button=swap.row();button.enabled=bool(s.marker_a or s.marker_b)
                button.operator('image_construction.fine_action',text='',icon='ARROW_LEFTRIGHT').action='SWAP'
                swap.separator(factor=.5)
            else:
                marker_field(col,c,s,'floor_marker_a')
                marker_field(col,c,s,'floor_marker_b')
            if action=='FLOOR':
                marker_field(col,c,s,'floor_marker_c')
                normal=col.split(factor=.65,align=True)
                normal.label(text='Floor Perpendicular Axis')
                normal.row(align=True).prop(s,'floor_axis',expand=True)
                col.prop(s,'reverse_floor')
            elif action=='AXIS':col.row(align=True).prop(s,'axis',expand=True)
            else:col.prop(s,'angle')
            col.operator('image_construction.fine_action',text=_ir_iface(title)).action=action
            if action=='AXIS':
                angle_row=col.row()
                try:angle_row.enabled=(marker(c.scene,s.marker_b)-marker(c.scene,s.marker_a)).length>=1e-8
                except ValueError:angle_row.enabled=False
                angle_row.prop(s,'axis_angle')
        body.separator()
        reset=body.row();reset.alert=True;reset.operator_context='INVOKE_DEFAULT'
        reset.operator('image_construction.fine_action',text='Reset Fine-Tuning',icon='LOOP_BACK').action='RESET'


@bpy.app.handlers.persistent
def follow_cursor(scene,*args):
    if not hasattr(scene,'image_construction_fine') or scene.as_pointer() in _busy:return
    s=scene.image_construction_fine
    if s.pending or s.pivot!='CURSOR' or not available(scene):return
    if (Vector(s.cursor_pivot)-scene.cursor.location).length<1e-8:return
    _busy.add(scene.as_pointer())
    try:
        # Rebase the existing transform around the new pivot; moving the cursor
        # itself must not reposition the reconstruction or reset its controls.
        s.cursor_pivot=scene.cursor.location
        s.alignment=encoded(controls_matrix(s).inverted()@matrix(s.applied))
    finally:_busy.discard(scene.as_pointer())


@bpy.app.handlers.persistent
def migrate_floor_fields(*args):
    for scene in bpy.data.scenes:
        s=scene.image_construction_fine
        if s.floor_fields_independent:continue
        s.floor_marker_a=s.marker_a;s.floor_marker_b=s.marker_b;s.floor_marker_c=s.marker_c
        s.floor_fields_independent=True


CLASSES=(ICFineSettings,IC_OT_fine_action,IC_OT_pick_marker,IC_OT_clear_marker,IC_PT_fine)
def register():
    from . import viewport_clutter
    viewport_clutter.register()
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.Scene.image_construction_fine=PointerProperty(type=ICFineSettings)
    bpy.app.handlers.depsgraph_update_post.append(follow_cursor)
    bpy.app.handlers.load_post.append(migrate_floor_fields)
    if hasattr(bpy.data,'scenes'):migrate_floor_fields()
    else:bpy.app.timers.register(migrate_floor_fields,first_interval=0.0)
def unregister():
    from . import viewport_clutter
    viewport_clutter.unregister()
    if migrate_floor_fields in bpy.app.handlers.load_post:bpy.app.handlers.load_post.remove(migrate_floor_fields)
    if bpy.app.timers.is_registered(migrate_floor_fields):bpy.app.timers.unregister(migrate_floor_fields)
    if follow_cursor in bpy.app.handlers.depsgraph_update_post:bpy.app.handlers.depsgraph_update_post.remove(follow_cursor)
    for handle in _picker_handlers:bpy.types.SpaceView3D.draw_handler_remove(handle,'WINDOW')
    _picker_handlers.clear()
    if bpy.app.timers.is_registered(select_sidebar):bpy.app.timers.unregister(select_sidebar)
    _sidebar_requests.clear()
    del bpy.types.Scene.image_construction_fine
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
    _busy.clear();_enum_cache.clear()


_sidebar_requests={}


def select_sidebar():
    for key,(window,scene) in list(_sidebar_requests.items()):
        try:
            if window.scene!=scene or not available(scene):
                _sidebar_requests.pop(key,None);continue
            areas=[a for a in window.screen.areas if a.type=='VIEW_3D']
            if not areas:continue  # Wait until the user returns from the image workspace.
            complete=True
            for area in areas:
                if not area.spaces.active.show_region_ui:
                    area.spaces.active.show_region_ui=True;area.tag_redraw();complete=False;continue
                region=next((r for r in area.regions if r.type=='UI'),None)
                if region is None or region.width<=1:
                    area.tag_redraw();complete=False;continue
                try:
                    region.active_panel_category='Image Construction'
                    complete=complete and region.active_panel_category=='Image Construction'
                    area.tag_redraw()
                except (TypeError,ValueError,RuntimeError):
                    area.tag_redraw();complete=False
            if complete:_sidebar_requests.pop(key,None)
        except (ReferenceError,AttributeError):_sidebar_requests.pop(key,None)
    return .25 if _sidebar_requests else None


def show_sidebar(context):
    window=context.window
    if not window:return
    _sidebar_requests[window.as_pointer()]=(window,context.scene)
    if not bpy.app.timers.is_registered(select_sidebar):
        bpy.app.timers.register(select_sidebar,first_interval=.1)

