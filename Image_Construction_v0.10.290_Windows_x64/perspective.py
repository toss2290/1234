"""Multi-view perspective matching with a shared world origin and reference length."""
from .i18n import iface as _ir_iface
import bpy,blf,gpu,json,hashlib,math,uuid
from pathlib import Path
from mathutils import Matrix,Vector
from bpy.props import BoolProperty,BoolVectorProperty,FloatProperty,FloatVectorProperty,EnumProperty,PointerProperty,StringProperty,CollectionProperty,IntProperty
from bpy_extras.io_utils import ImportHelper
from gpu_extras.batch import batch_for_shader
from .perspective_solver import solve,project,lens_sensitivity
from . import origin_sync,auto_setup,horizon,guide_appearance as appearance

_handler=None
_keymaps=[]
# Inset each segment along its original line so all eight handles are separate.
DEFAULT_GUIDES=(.19,.26,.51,.34, .235,.595,.515,.555, .58,.34,.82,.26, .575,.555,.775,.595)
DEFAULT_C=(.25,.25,.28,.7, .75,.25,.72,.7)
DEFAULT_ORIGIN=(.5,.5)
AXES=[('X','X','World X axis'),('Y','Y','World Y axis'),('Z','Z','World Z axis')]
COLORS=((1,.2,.16,1),(.25,1,.3,1),(.2,.5,1,1))


def active(c):
    from .projects import is_active,mode
    return c.scene is not None and is_active(c.scene) and mode(c.scene)=='PERSPECTIVE'


def canvas(c):
    return active(c) and c.area and c.area.type=='IMAGE_EDITOR' and c.region and c.region.type=='WINDOW' and c.space_data.mode=='VIEW' and c.space_data.image==c.scene.image_construction_match.image


_changing=set()


def changed(self,context):
    pointer=self.as_pointer()
    if pointer in _changing:return
    _changing.add(pointer)
    try:
        if self.image:
            try:
                matched=match(self)
            except ValueError as exc:self.status=str(exc)
            try:auto_setup.sync(self)
            except ValueError as exc:self.status=str(exc)
    finally:_changing.discard(pointer)
    if context and context.area:context.area.tag_redraw()
    from .live_guides import redraw
    redraw()


def floor_height_vector(s):
    offset=Vector((0,0,0))
    for axis,value in zip(s.viewer_plane,(s.project_offset_x,s.project_offset_y)):
        offset['XYZ'.index(axis)]=value
    offset[next(i for i in range(3) if 'XYZ'[i] not in s.viewer_plane)]+=s.floor_height_offset
    return offset


def update_floor_height(s,context):
    scene=s.id_data
    target=floor_height_vector(s);delta=target-Vector(s.floor_height_applied)
    if delta.length_squared==0:return
    for layer in scene.view_layers:layer.update()
    objects=list(scene.objects);matrices={o:o.matrix_world.copy() for o in objects}
    def depth(obj):
        count=0
        while obj.parent:count+=1;obj=obj.parent
        return count
    shift=Matrix.Translation(delta)
    for obj in sorted(objects,key=depth):
        obj.matrix_world=shift@matrices[obj]
        origin_sync.shift_baseline(obj,shift.translation)
    s.floor_height_applied=target
    from .live_guides import redraw
    redraw()
    for layer in scene.view_layers:layer.update()


def origin_changed(self,context):
    changed(self,context)


def image_changed(self,context):
    if self.as_pointer() in _changing:return
    # Native datablock selection also needs to update the project's image editor.
    if self.image:self.image.use_fake_user=True
    self.solution='';self.status='';self.preview_unit=0;self.origin_anchor=''
    changed(self,context)
    if context and context.scene==self.id_data and active(context):
        from .projects import refresh_images
        refresh_images(context,self.id_data)


SIGNED_AXES=[(sign+axis,sign+axis,'Guide direction along '+sign+axis,i*2+j) for i,axis in enumerate('XYZ') for j,sign in enumerate(('+','-'))]


def signed_get(s,which):
    axis=guide_axis(s,8) if which=='c' else getattr(s,'axis_'+which)
    return 'XYZ'.index(axis)*2+int(getattr(s,'reverse_'+which))


def signed_set(s,value,which):
    # Keep C implicit in saved projects, while exposing all three assignments equally.
    if signed_get(s,which)==value:return
    axes={'a':s.axis_a,'b':s.axis_b,'c':guide_axis(s,8)}
    signs={key:getattr(s,'reverse_'+key) for key in axes}
    target='XYZ'[value//2]
    other=next((key for key in axes if key!=which and axes[key]==target),None)
    if other:
        axes[other]=axes[which]
        signs[other]=signs[which]
    axes[which]=target;signs[which]=bool(value%2)
    if s.vanishing_mode=='3':
        # A single signed-axis edit must not turn a proper camera into a reflection.
        # Preserve the selected direction and correct an unselected guide pair.
        from .perspective_solver import solve
        data=orientation_payload(s)
        data.update(axes=['XYZ'.index(axes['a']),'XYZ'.index(axes['b'])],
                    signs=[-1 if signs['a'] else 1,-1 if signs['b'] else 1],
                    sign_c=-1 if signs['c'] else 1)
        try:solve(data)
        except ValueError as exc:
            if str(exc).startswith('Axis directions are mirrored.'):
                order=[key for key in s.axis_edit_order if key in 'abc' and key!=which]
                order += [key for key in 'abc' if key!=which and key not in order]
                correction=order[0]
                signs[correction]=not signs[correction]
    pointer=s.as_pointer();guarded=pointer in _changing
    _changing.add(pointer)
    try:
        s.axis_a=axes['a'];s.axis_b=axes['b']
        for key in signs:setattr(s,'reverse_'+key,signs[key])
        order=[key for key in s.axis_edit_order if key in 'abc' and key!=which]
        order += [key for key in 'abc' if key!=which and key not in order]
        s.axis_edit_order=''.join(order)+which
    finally:
        if not guarded:_changing.discard(pointer)
    if not guarded:changed(s,bpy.context)


def preview_toggle(s,value):
    if value:s.preview=s.preview_last if s.preview_last in {'PLANE','CUBE','CYLINDER'} else 'PLANE'
    else:
        if s.preview!='OFF':s.preview_last=s.preview
        s.preview='OFF'


def position_basis(s):
    data=orientation_payload(s)
    data['reference_basis']=[s.reference_axis,s.reference_length]
    for key in ('origin','depth'):data.pop(key)
    return json.dumps(data,sort_keys=True)


def position_anchor(s,r=None):
    r=r or result(s)
    if not r:return None
    try:
        anchor=json.loads(s.origin_anchor)
        if anchor['basis']==position_basis(s):return Vector(anchor['center'])
    except (ValueError,KeyError,TypeError):pass
    return Vector(r['center'])


def remember_origin(s):
    r=result(s)
    if r:
        center=position_anchor(s,r)
        s.origin_anchor=json.dumps(dict(basis=position_basis(s),center=list(center)))


def position_get(s):
    r=result(s)
    return tuple(position_anchor(s,r)-Vector(r['center'])) if r else (0,0,0)


def translate_origin(s,r,position):
    position=Vector(position)
    depth=(Matrix(r['world_to_camera'])@(position-Vector(r['center']))).z
    uv=project(r,position)
    if uv is None or depth<=.001:raise ValueError('Origin must remain in front of the camera.')
    axis=Vector((0,0,0));axis['XYZ'.index(s.reference_axis[-1])]=s.reference_length*(-1 if s.reference_axis[0]=='-' else 1)
    endpoint=project(r,position+axis)
    if endpoint is None:raise ValueError('Reference must remain in front of the camera.')
    data=orientation_payload(s);data['origin']=uv
    data['reference']=dict(end=endpoint,axis='XYZ'.index(s.reference_axis[-1]),sign=-1 if s.reference_axis[0]=='-' else 1,length=s.reference_length)
    solve(data)  # Validate before changing the image's origin or reference.
    delta=Vector(((endpoint[0]-uv[0])*r['width'],(endpoint[1]-uv[1])*r['height']))
    remember_origin(s)
    s.preview_unit=viewer_unit(s,r)
    _changing.add(s.as_pointer())
    try:
        s.depth=depth;s.origin=uv;s.reference_span=delta.length/r['width'];s.reference_end=endpoint
    finally:_changing.discard(s.as_pointer())
    changed(s,bpy.context)


def position_set(s,value):
    r=result(s)
    if not r:return
    try:translate_origin(s,r,Vector(value)-Vector(position_get(s)))
    except ValueError as exc:s.status=str(exc)


class IC_OT_origin_position_reset(bpy.types.Operator):
    bl_idname='image_construction.origin_position_reset'
    bl_label='Reset Origin Position'
    bl_description='Restore the origin placement from before moving it with the origin controls'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,c):return active(c) and result(c.scene.image_construction_match) is not None
    def execute(self,c):
        s=c.scene.image_construction_match
        try:translate_origin(s,result(s),-Vector(position_get(s)))
        except ValueError as exc:self.report({'ERROR'},_ir_iface(str(exc)));return {'CANCELLED'}
        return {'FINISHED'}


def dimension_unit(s):
    return s.preview_unit or .5


def dimension_axes(s,field):
    planar=['XYZ'.index(a) for a in s.viewer_plane]
    return {'preview_length':[planar[0]],'preview_width':[planar[1]],'preview_height':[next(i for i in range(3) if i not in planar)],'preview_size':planar}[field]


def dimension_get(s,field):
    negative=s.extend_from_origin and s.preview in {'PLANE','CUBE'} and s.guide_negative[dimension_axes(s,field)[0]]
    return 2*dimension_unit(s)*getattr(s,field)*(-1 if negative else 1)


def dimension_set(s,value,field):
    # Freeze the current preview basis before editing an absolute dimension.
    # Otherwise a scale solve can change the radius and alter the entered size.
    unit=dimension_unit(s)
    s.preview_unit=unit
    if s.extend_from_origin and s.preview in {'PLANE','CUBE'}:
        flags=list(s.guide_negative)
        for axis in dimension_axes(s,field):flags[axis]=value<0
        s.guide_negative=flags
    setattr(s,field,max(.000001,abs(value)/(2*unit)))


def lens_mode_changed(s,c):
    if s.as_pointer() in _changing:return
    from .pm_images import seed_lens
    seed_lens(s)
    changed(s,c)


def mode_items(s,c):
    items=[('2','2','Two perpendicular vanishing directions',2),('3','3','Three perpendicular vanishing directions',3)]
    if not s.id_data or len(s.id_data.ic_match_views)<=1:
        items.insert(0,('1','1','Single image; requires focal length and roll',1))
    return items


def mode_changed(s,c):
    if s.as_pointer() in _changing:return
    # One-point already forces FIXED in orientation_payload. Preserve the
    # saved two/three-point lens preference instead of overwriting it.
    changed(s,c)


def guide_axis(s,index):
    return s.axis_a if index<4 else s.axis_b if index<8 else next((a for a in 'XYZ' if a not in (s.axis_a,s.axis_b)),'Z')


def guide_values(s):
    return list(s.guides)+(list(s.guides_c) if s.vanishing_mode=='3' else [])


def set_guide_values(s,values):
    s.guides=values[:16]
    if len(values)>16:s.guides_c=values[16:]


def guide_count(s):return {'1':4,'2':8,'3':12}[s.vanishing_mode]


def camera_opacity_changed(s,c):
    from .pm_images import update_opacity
    update_opacity(s)


def display_guidelines_changed(s,c):
    from .live_guides import redraw
    redraw()


class ICMatchSettings(bpy.types.PropertyGroup):
    live_guiding:BoolProperty(default=False,options={'SKIP_SAVE','HIDDEN'})
    display_guidelines:BoolProperty(name='Display Guidelines',default=False,update=display_guidelines_changed,description='Show read-only perspective guidelines in the 3D camera view when not guiding')
    guidelines_visible:BoolProperty(name='Display Guidelines',get=lambda s:s.live_guiding or s.display_guidelines,set=lambda s,value:setattr(s,'display_guidelines',value),options={'SKIP_SAVE'},description='Guidelines remain visible while Guiding; your display preference is restored when Guiding ends')
    axis_edit_order:StringProperty(default='abc',options={'HIDDEN'})
    vanishing_mode:EnumProperty(name='Vanishing Points',items=mode_items,default=2,update=mode_changed)
    guides_c:FloatVectorProperty(size=8,default=DEFAULT_C,update=changed)
    reverse_c:BoolProperty(name='Reverse Axis C',default=False,update=changed)
    roll:FloatProperty(name='Roll',default=0,subtype='ANGLE',update=changed,description='Rotate the other axes around the vanishing direction; zero aligns Axis B with screen-up')
    canvas_calibrated:BoolProperty(default=False,options={'HIDDEN'})
    canvas_width:IntProperty(default=0,min=0)
    canvas_height:IntProperty(default=0,min=0)
    lens_canvas_factor:FloatProperty(default=1,min=.000001)
    lens_metadata_checked:BoolProperty(default=False)
    lens_source:StringProperty(default='')
    camera_image_opacity:FloatProperty(name='Image Opacity',default=1,min=0,max=1,subtype='FACTOR',update=camera_opacity_changed,description='Opacity of all P.Match camera background images in this project')
    open_fine:BoolProperty(default=False)
    open_fine_display:BoolProperty(default=False)
    open_fine_guides:BoolProperty(default=False)
    open_fine_origin:BoolProperty(default=False)
    open_fine_scale:BoolProperty(default=False)
    open_fine_live:BoolProperty(default=False)
    reference_axis:EnumProperty(name='Reference Direction',items=SIGNED_AXES,default='+X',update=changed,description='Shared world direction from O to R in every image')
    reference_length:FloatProperty(name='Reference Length',default=1,min=.000001,unit='LENGTH',update=changed,description='Shared distance from O to R; use 1 for an arbitrary common scale')
    reference_span:FloatProperty(default=-1,options={'HIDDEN'},update=changed)
    reference_end:FloatVectorProperty(name='Reference Endpoint',size=2,default=(.65,.5),update=changed)
    reference_ready:BoolProperty(name='Reference Placed',default=False,update=changed,description='Confirm O and R mark the same physical endpoints in this image')
    signed_a:EnumProperty(name='Axis A',items=SIGNED_AXES,get=lambda s:signed_get(s,'a'),set=lambda s,v:signed_set(s,v,'a'))
    signed_b:EnumProperty(name='Axis B',items=SIGNED_AXES,get=lambda s:signed_get(s,'b'),set=lambda s,v:signed_set(s,v,'b'))
    signed_c:EnumProperty(name='Axis C',items=SIGNED_AXES,get=lambda s:signed_get(s,'c'),set=lambda s,v:signed_set(s,v,'c'))
    preview:EnumProperty(name='3D Guide',items=[('OFF','Off','Hide the viewer',0),('CUBE','Cube','Box with highlighted floor-contact face',1),('PLANE','Plane','Plane oriented by the selected Floor Plane',2),('XZ','Legacy Plane','Plane',3),('YZ','Legacy Plane','Plane',4),('CYLINDER','Cylinder','Cylinder with highlighted floor-contact face',5)],default='OFF',update=changed)
    viewer_plane:EnumProperty(name='Floor Plane',items=[('XY','XY','Floor perpendicular to Z'),('YZ','YZ','Floor perpendicular to X'),('XZ','XZ','Floor perpendicular to Y')],default='XY',update=changed)
    preview_unit:FloatProperty(default=0,min=0,options={'HIDDEN'})
    preview_last:StringProperty(default='PLANE',options={'HIDDEN'})
    show_preview:BoolProperty(name='Show 3D Guide',get=lambda s:s.preview!='OFF',set=lambda s,v:preview_toggle(s,v))
    preview_opacity:FloatProperty(name='Opacity',default=.12,min=0,max=1,subtype='FACTOR')
    preview_length:FloatProperty(name='Length',default=1,min=.000001,update=changed)
    preview_width:FloatProperty(name='Width',default=1,min=.000001,update=changed)
    preview_height:FloatProperty(name='Height',default=1,min=.000001,update=changed)
    preview_offset:FloatVectorProperty(name='Offset',size=3,default=(0,0,0),unit='LENGTH',update=changed)
    extend_from_origin:BoolProperty(name='Extend From Origin',default=False,update=changed,description='Anchor a Plane or Cube corner at O and extend along positive world axes as its size changes')
    guide_negative:BoolVectorProperty(name='Negative Direction',size=3,default=(False,False,False),update=changed,description='Extend from O along the negative direction of each enabled world axis')
    preview_size:FloatProperty(name='Size',default=1,min=.000001,update=changed,description='Visual guide size relative to camera distance; does not change calibration or scene geometry')
    guide_length:FloatProperty(name='Length',unit='LENGTH',subtype='DISTANCE',get=lambda s:dimension_get(s,'preview_length'),set=lambda s,v:dimension_set(s,v,'preview_length'),description='Actual guide dimension in scene units')
    guide_width:FloatProperty(name='Width',unit='LENGTH',subtype='DISTANCE',get=lambda s:dimension_get(s,'preview_width'),set=lambda s,v:dimension_set(s,v,'preview_width'),description='Actual guide dimension in scene units')
    guide_height:FloatProperty(name='Height',unit='LENGTH',subtype='DISTANCE',get=lambda s:dimension_get(s,'preview_height'),set=lambda s,v:dimension_set(s,v,'preview_height'),description='Actual guide dimension in scene units')
    guide_size:FloatProperty(name='Size',unit='LENGTH',subtype='DISTANCE',get=lambda s:dimension_get(s,'preview_size'),set=lambda s,v:dimension_set(s,v,'preview_size'),description='Actual guide dimension in scene units')
    image:PointerProperty(type=bpy.types.Image,update=image_changed)
    image_opacity:FloatProperty(name='Image Opacity',default=1,min=.01,max=1,subtype='FACTOR',description='Fade the image into the editor background without fading the guides or changing the source image')
    origin_anchor:StringProperty(default='',options={'HIDDEN'})
    origin_position:FloatVectorProperty(name='Origin Position',size=3,subtype='TRANSLATION',unit='LENGTH',get=position_get,set=position_set,description='World-axis displacement from the starting origin placement; synchronized with the origin gizmo')
    drag_target:EnumProperty(name='Drag Target',items=[('ALL','All Handles','Allow dragging any visible handle'),('GUIDES','Guide Handles','Move only A/B guide endpoints'),('ORIGIN','Origin','Move only O; useful when handles overlap'),('REFERENCE','Scale Reference','Move only R',5),('PRINCIPAL','Principal Point','Move only P; select Manual principal point first',4)],default='ALL')
    guides:FloatVectorProperty(size=16,default=DEFAULT_GUIDES,update=changed)
    origin:FloatVectorProperty(name='Origin',size=2,default=DEFAULT_ORIGIN,update=origin_changed)
    principal:FloatVectorProperty(name='Principal Point',size=2,default=(.5,.5),update=changed)
    principal_mode:EnumProperty(name='Principal Point',items=[('CENTER','Image Center','Use the image center for an uncropped image'),('MANUAL','Manual','Drag P to the optical center; useful when the image crop is known')],default='CENTER',update=changed)
    axis_a:EnumProperty(name='Axis A',items=AXES,default='X',description='Two guide segments follow edges parallel to this world axis',update=changed)
    axis_b:EnumProperty(name='Axis B',items=AXES,default='Y',description='Choose an axis perpendicular to Axis A',update=changed)
    reverse_a:BoolProperty(name='Reverse A',description='Reverse the positive world direction of the first guide pair',update=changed)
    reverse_b:BoolProperty(name='Reverse B',description='Reverse the positive world direction of the second guide pair',update=changed)
    lens_mode:EnumProperty(name='Lens',items=[('AUTO','Automatic','Infer focal length from two perpendicular vanishing directions'),('FIXED','Known Lens','Use a focal length referenced to a 36 mm wide sensor')],default='AUTO',update=lens_mode_changed)
    lens:FloatProperty(name='Focal Length (36 mm Sensor)',default=50,min=1,max=2000,description='Horizontal 36 mm sensor equivalent; not necessarily the physical lens on a smaller sensor',update=changed)
    depth:FloatProperty(name='Camera Depth',default=10,min=.001,subtype='DISTANCE',description='Distance along the camera viewing direction to the origin',update=changed)
    lock_guidelines:BoolProperty(name='Lock Guidelines',description='Keep guideline direction and position fixed; drag handles along each line to extend or shorten it',default=False)
    open_axes_appearance:BoolProperty(default=False)
    guide_handle_type:EnumProperty(name='Handle Type',items=[('SOLID','Solid','Filled circular guideline handles'),('HOLLOW','Hollow','Outlined circular guideline handles')],default='SOLID',update=appearance.redraw)
    guide_handle_size:FloatProperty(name='Handle Size',default=5,min=2,max=18,update=appearance.redraw,description='Guide handle radius in screen pixels')
    guide_line_width:FloatProperty(name='Line Thickness',default=1.5,min=.5,max=6,update=appearance.redraw,description='Main guide line thickness in screen pixels')
    show_guides:BoolProperty(name='Show Guides',default=True)
    solution:StringProperty(options={'HIDDEN'})
    status:StringProperty(options={'HIDDEN'})
    camera:PointerProperty(type=bpy.types.Object)
    cameras_unselectable:BoolProperty(default=False,options={'HIDDEN'})
    import_guide_mesh:BoolProperty(name='Import 3D Guide Mesh',default=False,description='Import a new guide mesh on Create/Update Setup, preserving existing meshes; automatically unchecks after import')
    guide_mesh:PointerProperty(type=bpy.types.Object)
    center_project_on_create:BoolProperty(name='Center Project at World Origin',default=False,update=auto_setup.centered_changed,description='Center the imported guide floor and move the entire project with it')
    project_translation:FloatVectorProperty(size=3,default=(0,0,0),options={'HIDDEN'})
    project_offset_x:FloatProperty(name='X Translation',default=0,unit='LENGTH',subtype='DISTANCE',update=update_floor_height,description='Move the entire project along the first floor-plane axis, preserving camera and mesh alignment')
    project_offset_y:FloatProperty(name='Y Translation',default=0,unit='LENGTH',subtype='DISTANCE',update=update_floor_height,description='Move the entire project along the second floor-plane axis, preserving camera and mesh alignment')
    floor_height_offset:FloatProperty(name='Floor Height Offset',default=0,unit='LENGTH',subtype='DISTANCE',update=update_floor_height,description='Raise or lower the entire project perpendicular to the selected floor plane')
    floor_height_applied:FloatVectorProperty(size=3,default=(0,0,0),options={'HIDDEN'})
    relink_report:StringProperty(options={'SKIP_SAVE'})
    open_image:BoolProperty(default=True)
    open_guides:BoolProperty(default=False)
    open_origin:BoolProperty(default=False)
    open_camera:BoolProperty(default=False)



# The scene settings remain the active editing buffer for legacy projects.
# Inactive views preserve their own settings and datablock references.
VIEW_FIELDS = ('axis_edit_order','vanishing_mode','guides_c','reverse_c','roll','reference_span','reference_end','guides','origin','principal','principal_mode',
    'axis_a','axis_b','reverse_a','reverse_b','lens_mode','lens','depth','origin_anchor',
    'lens_canvas_factor','lens_metadata_checked','lens_source','lock_guidelines','show_guides','solution','status')

class ICMatchView(bpy.types.PropertyGroup):
    uid:StringProperty()
    source_image:PointerProperty(type=bpy.types.Image)
    image:PointerProperty(type=bpy.types.Image)
    camera:PointerProperty(type=bpy.types.Object)
    guide_mesh:PointerProperty(type=bpy.types.Object)
    state:StringProperty(default='{}')

def save_view(scene):
    views=scene.ic_match_views
    index=scene.ic_match_loaded
    s=scene.image_construction_match
    if not (0<=index<len(views)):return
    v=views[index];v.image=s.image;v.camera=s.camera;v.guide_mesh=s.guide_mesh
    data={}
    for key in VIEW_FIELDS:
        value=getattr(s,key)
        data[key]=list(value) if isinstance(value,bpy.types.bpy_prop_array) else value
    v.state=json.dumps(data)

def ensure_views(scene):
    for view in scene.ic_match_views:
        if not view.uid:view.uid=uuid.uuid4().hex
    if not scene.ic_match_views and scene.image_construction_match.image:
        v=scene.ic_match_views.add();v.uid=uuid.uuid4().hex;v.name=scene.image_construction_match.image.name
        scene.ic_match_loaded=0
        save_view(scene)

def select_view(scene,context):
    if scene.get('_ic_match_switching'):return
    index=scene.ic_match_index
    if not 0<=index<len(scene.ic_match_views):return
    save_view(scene)
    s=scene.image_construction_match;v=scene.ic_match_views[index]
    if index!=scene.ic_match_loaded:s.live_guiding=False
    _changing.add(s.as_pointer())
    try:
        state=json.loads(v.state)
        s.axis_edit_order=state.get('axis_edit_order','abc')
        s.vanishing_mode=state.get('vanishing_mode','2');s.guides_c=state.get('guides_c',DEFAULT_C);s.reverse_c=state.get('reverse_c',False);s.roll=state.get('roll',0)
        s.lens_canvas_factor=state.get('lens_canvas_factor',1);s.lens_metadata_checked=state.get('lens_metadata_checked',False);s.lens_source=state.get('lens_source','')
        s.reference_span=state.get('reference_span',-1);s.reference_end=state.get('reference_end',(.65,.5))
        for key,value in state.items():
            if key in VIEW_FIELDS:setattr(s,key,value)
        s.image=v.image;s.camera=v.camera
        scene.ic_match_loaded=index
    finally:_changing.discard(s.as_pointer())
    changed(s,context)
    if s.camera and s.camera in scene.objects[:]:
        from .camera_link import align_frame
        if not scene.get('_ic_building_cameras'):align_frame(scene,s.camera)
        scene.camera=s.camera
    else:scene.camera=None
    if s.image:
        scene.render.resolution_x=s.image.size[0];scene.render.resolution_y=s.image.size[1]
        scene.render.pixel_aspect_x=1;scene.render.pixel_aspect_y=1
    if context:
        from .projects import refresh_images
        refresh_images(context,scene)
        from .camera_link import views,remember
        if s.camera:
            from .project_views import follows_editor
            for window,area,space in views(scene):
                if space.use_local_camera and follows_editor(window.screen,area):space.camera=s.camera
                area.tag_redraw()
        remember(scene)
        for window in context.window_manager.windows:
            for area in window.screen.areas:area.tag_redraw()

def add_view(scene,image):
    scene.image_construction_match.live_guiding=False
    ensure_views(scene);save_view(scene)
    from .pm_images import adopt_calibrated_canvas,fit_new_view
    adopt_calibrated_canvas(scene)
    if scene.image_construction_match.vanishing_mode=='1' and scene.ic_match_views:raise ValueError('One-point mode supports one image. Switch to 2 or 3 Vanishing Points before adding images.')
    if len(scene.ic_match_views)>=24:raise ValueError('Project limit of 24 images reached.')
    image.use_fake_user=True
    s=scene.image_construction_match
    _changing.add(s.as_pointer())
    try:
        s.image=image;s.camera=None
        s.lens_canvas_factor=1;s.lens_metadata_checked=False;s.lens_source=''
        s.axis_edit_order='abc';s.guides=DEFAULT_GUIDES;s.guides_c=DEFAULT_C;s.roll=0;s.origin=DEFAULT_ORIGIN;s.principal=(.5,.5);s.principal_mode='CENTER';s.lens_mode='FIXED' if s.vanishing_mode=='1' else 'AUTO';s.lens=50
        s.solution='';s.status='Align the axes and origin to the same object in this view.'
        s.origin_anchor='';s.reference_span=.15;s.reference_end=(.65,.5)
    finally:_changing.discard(s.as_pointer())
    from .pm_images import seed_lens
    _changing.add(s.as_pointer())
    try:seed_lens(s)
    finally:_changing.discard(s.as_pointer())
    v=scene.ic_match_views.add();v.uid=uuid.uuid4().hex;v.name=image.name
    scene.ic_match_loaded=len(scene.ic_match_views)-1
    save_view(scene)
    scene['_ic_match_switching']=True
    try:scene.ic_match_index=scene.ic_match_loaded
    finally:del scene['_ic_match_switching']
    fit_new_view(scene,v)

class IC_UL_match_views(bpy.types.UIList):
    def draw_item(self,c,layout,data,item,icon,active_data,active_propname,index):
        layout.prop(item,'name',text='',emboss=False,icon='IMAGE_DATA')
        if item.camera:layout.label(text='',icon='CAMERA_DATA')


def reorder_views(scene,order):
    save_view(scene)
    views=scene.ic_match_views
    selected=views[scene.ic_match_index].uid if views else None
    scene['_ic_match_switching']=True
    try:
        for target,uid in enumerate(order):
            source=next((i for i,v in enumerate(views) if v.uid==uid),-1)
            if source>=0:views.move(source,target)
        index=next((i for i,v in enumerate(views) if v.uid==selected),0)
        scene.ic_match_loaded=index;scene.ic_match_index=index
    finally:del scene['_ic_match_switching']


def move_view(scene,uid,target):
    ensure_views(scene)
    order=[v.uid for v in scene.ic_match_views]
    if uid not in order:return
    order.remove(uid);order.insert(max(0,min(len(order),target)),uid)
    reorder_views(scene,order)

class IC_OT_match_remove_view(bpy.types.Operator):
    bl_idname='image_construction.match_remove_view'
    bl_label='Remove Image View'
    bl_description='Remove this view from the project; keep its source image and generated objects'
    bl_options={'UNDO'}
    def execute(self,c):
        scene=c.scene;ensure_views(scene)
        scene.image_construction_match.live_guiding=False
        if not scene.ic_match_views:return {'CANCELLED'}
        index=scene.ic_match_index
        scene.ic_match_views.remove(index);scene.ic_match_loaded=-1
        if scene.ic_match_views:
            scene.ic_match_index=min(index,len(scene.ic_match_views)-1)
            select_view(scene,c)
        else:
            s=scene.image_construction_match
            s.image=None;s.camera=None;s.guide_mesh=None;s.solution='';s.status=''
            scene.camera=None
        return {'FINISHED'}

def positive_guide_end(s,r,points,i):
    # Differentiate projection at the segment midpoint along the solved +axis.
    axis='XYZ'.index(guide_axis(s,i))
    mid=(Vector(points[i])+Vector(points[i+1]))*.5
    x=mid.x*r['width'];y=(1-mid.y)*r['height']
    d=Vector(r['world_to_camera'][j][axis] for j in range(3))
    delta=Vector((r['focal_px']*d.x-(x-r['principal'][0])*d.z,
                  -(r['focal_px']*d.y-(y-r['principal'][1])*d.z)))
    segment=Vector(((points[i+1][0]-points[i][0])*r['width'],
                    (points[i+1][1]-points[i][1])*r['height']))
    return i+1 if segment.dot(delta)>=0 else i


def retire_distance_settings(s):
    # Preserve the last solved placement when opening a distance-calibrated project.
    if s.get('use_scale',False) and s.solution:
        try:
            previous=json.loads(s.solution)
            depth=-(Matrix(previous['world_to_camera'])@Vector(previous['center'])).z
            if depth>0:
                s['depth']=depth
                if not s.preview_unit:s['preview_unit']=max(.01,Vector(previous['center']).length*.12)
        except (ValueError,KeyError,TypeError):pass
    for key in ('use_scale','scale_start','scale_face','scale_depth_ratio','scale_independent','reference','scale_axis','distance'):
        if key in s:del s[key]
    if s.get('drag_target')==3:s['drag_target']=0


def orientation_payload(s):
    return dict(vanishing_mode=s.vanishing_mode,guides_c=list(s.guides_c),sign_c=-1 if s.reverse_c else 1,roll=s.roll,size=list(s.image.size) if s.image else [0,0],guides=list(s.guides),origin=list(s.origin),principal=list(s.principal) if s.principal_mode=='MANUAL' else [.5,.5],axes=['XYZ'.index(s.axis_a),'XYZ'.index(s.axis_b)],signs=[-1 if s.reverse_a else 1,-1 if s.reverse_b else 1],lens_mode='FIXED' if s.vanishing_mode=='1' else s.lens_mode,lens=s.lens*s.lens_canvas_factor,depth=10)


def reference_direction(s,data=None):
    data=data or orientation_payload(s);r=solve(data)
    axis='XYZ'.index(s.reference_axis[-1]);sign=-1 if s.reference_axis[0]=='-' else 1
    d=Vector(r['world_to_camera'][j][axis]*sign for j in range(3))
    x=s.origin[0]*r['width']-r['principal'][0]
    y=(1-s.origin[1])*r['height']-r['principal'][1]
    direction=Vector((r['focal_px']*d.x-x*d.z,-r['focal_px']*d.y+y*d.z))
    if direction.length<1e-7:raise ValueError('Reference axis points into the camera. Choose another axis.')
    return direction.normalized()


def reference_distance(s,direction):
    if s.reference_span>=0:return max(13/s.image.size[0],s.reference_span)
    delta=Vector(((s.reference_end[0]-s.origin[0])*s.image.size[0],(s.reference_end[1]-s.origin[1])*s.image.size[1]))
    distance=delta.dot(direction)/s.image.size[0]
    return distance if distance>=13/s.image.size[0] else .15


def reference_point(s,data=None):
    direction=reference_direction(s,data);distance=reference_distance(s,direction)*s.image.size[0]
    return (s.origin[0]+direction.x*distance/s.image.size[0],s.origin[1]+direction.y*distance/s.image.size[1])


def move_reference(s,uv):
    direction=reference_direction(s)
    delta=Vector(((uv[0]-s.origin[0])*s.image.size[0],(uv[1]-s.origin[1])*s.image.size[1]))
    s.reference_span=max(13/s.image.size[0],delta.dot(direction)/s.image.size[0])


def payload(s):
    data=orientation_payload(s)
    data['reference']=dict(end=reference_point(s,data),axis='XYZ'.index(s.reference_axis[-1]),sign=-1 if s.reference_axis[0]=='-' else 1,length=s.reference_length)
    return data




def fingerprint(s):
    return hashlib.sha256(json.dumps(dict(input=orientation_payload(s),reference=[s.reference_axis,s.reference_length,s.reference_span,list(s.reference_end) if s.reference_span<0 else None],image=s.image.name if s.image else ''),sort_keys=True).encode()).hexdigest()


def result(s):
    if not s.solution:return None
    r=json.loads(s.solution)
    return r if r.get('fingerprint')==fingerprint(s) else None


_sensitivity_cache={}


def calibration_diagnostic(s):
    data=orientation_payload(s)
    key=json.dumps({k:data[k] for k in ('vanishing_mode','guides_c','sign_c','roll','size','guides','principal','axes','signs','lens_mode','lens')},sort_keys=True)
    if key not in _sensitivity_cache:
        if len(_sensitivity_cache)>32:_sensitivity_cache.clear()
        _sensitivity_cache[key]=lens_sensitivity(data)
    return _sensitivity_cache[key]


def guide_export_signature(s):
    return json.dumps([s.preview_unit,s.preview,s.viewer_plane,s.preview_unit,s.preview_size,s.preview_length,s.preview_width,s.preview_height,list(s.preview_offset),s.extend_from_origin,list(s.guide_negative)])


def export_outdated(s):
    r=result(s)
    if not r or not s.camera:return False
    if s.camera.get('ic_match_fingerprint')!=r['fingerprint']:return True
    if s.import_guide_mesh and s.preview!='OFF':
        return not s.guide_mesh or s.guide_mesh.get('ic_guide_signature')!=guide_export_signature(s)
    return False


def match(s):
    retire_distance_settings(s)
    data=payload(s)
    pointer=s.as_pointer();guarded=pointer in _changing;_changing.add(pointer)
    try:
        s.reference_span=reference_distance(s,reference_direction(s));s.reference_end=data['reference']['end']
    finally:
        if not guarded:_changing.discard(pointer)
    r=solve(data)
    r['fingerprint']=fingerprint(s);r['lens_sensitivity']=calibration_diagnostic(s)
    s.solution=json.dumps(r);s.status='View matched.' if auto_setup.camera_ok(s.id_data,s.camera) else f'View matched. Click {auto_setup.action_label(s.id_data)} to add the camera.'
    return r


class IC_OT_match_import(bpy.types.Operator,ImportHelper):
    bl_idname='image_construction.match_import'
    bl_label='Add Image(s)'
    bl_description='Add views of the same object using shared origin and scale references'
    bl_options={'UNDO'}
    filter_glob:StringProperty(default='*.jpg;*.jpeg;*.png;*.tif;*.tiff',options={'HIDDEN'})
    files:CollectionProperty(type=bpy.types.OperatorFileListElement)
    directory:StringProperty(subtype='DIR_PATH')
    @classmethod
    def poll(cls,c):return active(c)
    def execute(self,c):
        paths=[str(Path(self.directory)/item.name) for item in self.files] if self.files else [self.filepath]
        imported=0
        for path in paths:
            self.filepath=path
            if 'FINISHED' in self.import_one(c):imported+=1
        return {'FINISHED'} if imported else {'CANCELLED'}

    def import_one(self,c):
        try:
            from PIL import Image
            with Image.open(self.filepath) as source:
                if source.getexif().get(274,1)!=1:raise ValueError('Export the image upright with EXIF rotation baked in before importing.')
                if min(source.size)<64 or source.width*source.height>100_000_000:raise ValueError('Use an image at least 64 pixels per side and at most 100 megapixels.')
            image=bpy.data.images.load(self.filepath,check_existing=True)
            if min(image.size)<1:raise ValueError('The image could not be loaded.')
            s=c.scene.image_construction_match
            if s.image:s.image.use_fake_user=True
            add_view(c.scene,image);changed(s,c)
            from .projects import refresh_images
            refresh_images(c,c.scene)
            if c.area and c.area.type=='IMAGE_EDITOR':
                region=next((r for r in c.area.regions if r.type=='WINDOW'),None)
                if region:
                    with c.temp_override(region=region):bpy.ops.image.view_all(fit_view=True)
            return {'FINISHED'}
        except Exception as exc:self.report({'ERROR'},_ir_iface(str(exc)));return {'CANCELLED'}


class IC_OT_match_reset(bpy.types.Operator):
    bl_idname='image_construction.match_reset'
    bl_label='Reset Guides'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,c):return active(c) and c.scene.image_construction_match.image is not None
    def execute(self,c):
        s=c.scene.image_construction_match
        _changing.add(s.as_pointer())
        try:
            s.origin_anchor='';s.preview_unit=0;s.solution='';s.axis_edit_order='abc';s.guides=DEFAULT_GUIDES;s.guides_c=DEFAULT_C;s.roll=0;s.origin=DEFAULT_ORIGIN;s.principal=(.5,.5);s.principal_mode='CENTER';s.lens_mode='FIXED' if s.vanishing_mode=='1' else 'AUTO';s.lens=50
        finally:_changing.discard(s.as_pointer())
        changed(s,c)
        return {'FINISHED'}


class IC_OT_match_solve(bpy.types.Operator):
    bl_idname='image_construction.match_solve'
    bl_label='Match Perspective'
    bl_description='Estimate the camera from two perpendicular vanishing directions, the principal point and the origin'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,c):return active(c) and c.scene.image_construction_match.image is not None
    def execute(self,c):
        s=c.scene.image_construction_match
        try:match(s)
        except ValueError as exc:
            s.status=str(exc);self.report({'ERROR'},_ir_iface(str(exc)));return {'CANCELLED'}
        return {'FINISHED'}


def guide_floor_center(s,signed=True):
    # Same center as viewer_faces / solid_faces, independent of visibility.
    if s.extend_from_origin and s.preview in {'PLANE','CUBE'}:
        center=Vector((0,0,0));i,j=['XYZ'.index(a) for a in s.viewer_plane]
        radius=dimension_unit(s)
        center[i]=radius*(s.preview_length if s.preview=='CUBE' else s.preview_size)
        center[j]=radius*(s.preview_width if s.preview=='CUBE' else s.preview_size)
        if signed:
            for axis in range(3):
                if s.guide_negative[axis]:center[axis]*=-1
        return center
    return Vector(tuple(s.preview_offset[i] if 'XYZ'[i] in s.viewer_plane else 0.0 for i in range(3)))


def center_project(scene):
    s=scene.image_construction_match;guide=s.guide_mesh
    if not auto_setup.guide_ok(s):raise ValueError('Import a guide mesh first.')
    if not auto_setup.can_center(s):raise ValueError('Centering is disabled because the guide mesh has been modified.')
    if guide.mode!='OBJECT':raise ValueError('Leave Edit Mode before centering the project.')
    # Freshly assigned locations have not necessarily reached matrix_world yet.
    # Evaluate before capturing transforms, especially on the first Create.
    for layer in scene.view_layers:layer.update()
    axis=int(guide.get('ic_floor_axis',next(i for i in range(3) if 'XYZ'[i] not in s.viewer_plane)))
    if not guide.data.vertices:raise ValueError('The guide mesh has no floor geometry.')
    low=min(v.co[axis] for v in guide.data.vertices)
    extent=max(v.co[axis] for v in guide.data.vertices)-low
    if guide.get('ic_floor_negative',False):low+=extent
    floor=[v.co.copy() for v in guide.data.vertices if abs(v.co[axis]-low)<=max(1e-6,extent*1e-6)]
    # The imported floor is a rectangle or a regular cylinder cap.
    local=sum(floor,Vector())/len(floor)
    center=guide.matrix_world@local-floor_height_vector(s)
    objects=list(scene.objects)
    if any(len(o.users_scene)>1 for o in objects):
        raise ValueError('Make project objects single-user between scenes before centering.')
    matrices={o:o.matrix_world.copy() for o in objects}
    if guide.data.users>1:guide.data=guide.data.copy()
    guide.data.transform(Matrix.Translation(-local));guide.data.update()
    guide['ic_guide_mesh_baseline']=auto_setup.mesh_signature(guide)
    matrices[guide]=matrices[guide]@Matrix.Translation(local)
    shift=Matrix.Translation(-center)
    def depth(obj):
        count=0
        while obj.parent:count+=1;obj=obj.parent
        return count
    for obj in sorted(objects,key=depth):
        obj.matrix_world=shift@matrices[obj]
        origin_sync.shift_baseline(obj,shift.translation)
    s.project_translation=Vector(s.project_translation)-center
    if not s.center_project_on_create:
        pointer=s.as_pointer();guarded=pointer in _changing;_changing.add(pointer)
        try:s.center_project_on_create=True
        finally:
            if not guarded:_changing.discard(pointer)
    bpy.context.view_layer.update()
    return center


def restore_project_placement(scene):
    s=scene.image_construction_match
    offset=Vector(s.project_translation)
    if offset.length_squared==0:return
    objects=list(scene.objects)
    if any(len(o.users_scene)>1 for o in objects):
        raise ValueError('Make project objects single-user between scenes before restoring placement.')
    for layer in scene.view_layers:layer.update()
    matrices={o:o.matrix_world.copy() for o in objects}
    shift=Matrix.Translation(-offset)
    def depth(obj):
        count=0
        while obj.parent:count+=1;obj=obj.parent
        return count
    for obj in sorted(objects,key=depth):
        obj.matrix_world=shift@matrices[obj]
        origin_sync.shift_baseline(obj,shift.translation)
    s.project_translation=(0,0,0)
    for layer in scene.view_layers:layer.update()


class IC_OT_match_center_project(bpy.types.Operator):
    bl_idname='image_construction.match_center_project'
    bl_label='Center Project'
    bl_description='Center the project at the imported guide floor; disabled after the guide mesh is modified'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c):
        s=c.scene.image_construction_match
        return active(c) and auto_setup.can_center(s)
    def execute(self,c):
        try:center_project(c.scene)
        except ValueError as exc:self.report({'ERROR'},_ir_iface(str(exc)));return {'CANCELLED'}
        self.report({'INFO'},_ir_iface('Project centered at world origin.'));return {'FINISHED'}



def create_guide_mesh(scene,r,new_mesh=False):
    import bmesh
    s=scene.image_construction_match
    faces=viewer_faces(s,r)
    if not faces:return None
    vertices=[];polygons=[];indices={}
    for points,_ in faces:
        polygon=[]
        for point in points:
            key=tuple(Vector(point))
            if key not in indices:indices[key]=len(vertices);vertices.append(key)
            polygon.append(indices[key])
        polygons.append(polygon)
    mesh=bpy.data.meshes.new('Perspective Guide '+s.preview.title())
    mesh.from_pydata(vertices,[],polygons)
    bm=bmesh.new()
    try:
        bm.from_mesh(mesh)
        bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
        bm.normal_update()
        if len(bm.faces)==1:
            normal=next(i for i in range(3) if 'XYZ'[i] not in s.viewer_plane)
            if next(iter(bm.faces)).normal[normal]<0:bmesh.ops.reverse_faces(bm,faces=list(bm.faces))
        bm.to_mesh(mesh)
    finally:bm.free()
    mesh.update()
    obj=None if new_mesh else s.guide_mesh
    if obj and (obj.type!='MESH' or obj not in scene.objects[:] or not obj.get('ic_perspective_guide') or len(obj.users_scene)>1):obj=None
    if obj is None:
        obj=bpy.data.objects.new('Image Construction Guide',mesh)
        scene.collection.objects.link(obj);obj['ic_perspective_guide']=True;s.guide_mesh=obj
    else:
        previous=obj.data;obj.data=mesh
        if previous.users==0:bpy.data.meshes.remove(previous)
    floor=guide_floor_center(s)
    mesh.transform(Matrix.Translation(-floor))
    obj.matrix_world=Matrix.Translation(floor+Vector(s.project_translation)+floor_height_vector(s))
    obj['ic_floor_axis']=next(i for i in range(3) if 'XYZ'[i] not in s.viewer_plane)
    obj['ic_floor_negative']=bool(s.extend_from_origin and s.preview=='CUBE' and s.guide_negative[obj['ic_floor_axis']])
    obj['ic_guide_mesh_baseline']=auto_setup.mesh_signature(obj)
    obj['ic_guide_shape']=s.preview;obj['ic_match_fingerprint']=r['fingerprint'];obj['ic_guide_signature']=guide_export_signature(s)
    if new_mesh:s.import_guide_mesh=False
    return obj


def create_camera(scene,create_mesh=True):
    s=scene.image_construction_match;r=result(s)
    if not r:raise ValueError('Adjust the perspective guides and reference until the match is valid.')
    from .pm_images import lock_calibrated_canvas
    lock_calibrated_canvas(s)
    camera=s.camera
    if camera and (camera not in scene.objects[:] or not camera.get('ic_perspective_camera') or len(camera.users_scene)>1):camera=None
    if camera is None:
        camera=bpy.data.objects.new('P.Match - '+s.image.name,bpy.data.cameras.new('Perspective Match'))
        scene.collection.objects.link(camera);camera['ic_perspective_camera']=True;s.camera=camera
        camera.hide_select=s.cameras_unselectable
    elif camera.data.users>1:camera.data=camera.data.copy()
    data=camera.data;data.type='PERSP';data.sensor_fit='HORIZONTAL';data.sensor_width=36
    data.display_size=scene.image_construction_fine.camera_display_size
    data.lens=r['lens_mm']
    # Blender's shifts use horizontal sensor width in both axes.
    data.shift_x=(r['width']/2-r['principal'][0])/r['width']
    data.shift_y=(r['principal'][1]-r['height']/2)/r['width']
    rotation=Matrix(r['world_to_camera']).transposed()@Matrix.Diagonal(Vector((1,-1,-1)))
    transform=rotation.to_4x4();transform.translation=Vector(r['center'])+Vector(s.project_translation)+floor_height_vector(s)
    camera.matrix_world=transform
    camera['ic_match_base_center']=list(transform.translation)
    data.show_background_images=True;data.background_images.clear()
    background=data.background_images.new();background.image=s.image;background.alpha=s.camera_image_opacity;background.display_depth='BACK';background.frame_method='FIT'
    data.clip_start=.001;data.clip_end=max(1000,Vector(r['center']).length*100)
    scene.camera=camera;scene.render.resolution_x=r['width'];scene.render.resolution_y=r['height'];scene.render.resolution_percentage=100
    scene.render.pixel_aspect_x=1;scene.render.pixel_aspect_y=1
    camera['ic_match_fingerprint']=r['fingerprint'];s.status='Camera updated.'
    if create_mesh and s.import_guide_mesh and s.preview!='OFF':
        create_guide_mesh(scene,r,new_mesh=True);s.status='Camera updated and new 3D guide mesh imported.'
    save_view(scene)
    return camera


def setup_camera_timeline(scene,cameras):
    # Track only our generated bindings; preserve unrelated timeline markers.
    previous=json.loads(scene.get('ic_match_timeline','[]'))
    for record in previous:
        marker=scene.timeline_markers.get(record['name'])
        if marker and marker.camera and marker.camera.get('ic_perspective_camera') and marker.camera.name==record['camera']:
            scene.timeline_markers.remove(marker)
    available=set(cameras)
    views=[v for v in scene.ic_match_views if v.camera in available]
    records=[];names={m.name for m in scene.timeline_markers}
    for frame,view in enumerate(views,1):
        base=f'P.Match {frame:02d} - {view.name}'[:50];name=base;suffix=1
        while name in names:name=f'{base}.{suffix:03d}';suffix+=1
        marker=scene.timeline_markers.new(name,frame=frame);marker.camera=view.camera
        records.append(dict(name=marker.name,camera=view.camera.name));names.add(marker.name)
    scene['ic_match_timeline']=json.dumps(records)
    scene.frame_start=1;scene.frame_end=max(1,len(views))
    if scene.use_preview_range:
        scene.frame_preview_start=1;scene.frame_preview_end=scene.frame_end
    selected=scene.image_construction_match.camera
    frame=next((i for i,v in enumerate(views,1) if v.camera==selected),1)
    scene.frame_set(frame)
    from .camera_link import remember
    remember(scene)


def create_cameras(scene,context=None):
    ensure_views(scene);save_view(scene)
    if not scene.ic_match_views:raise ValueError('Add an image first.')
    s=scene.image_construction_match
    update_floor_height(s,context)
    if not (auto_setup.can_center(s) and s.center_project_on_create):restore_project_placement(scene)
    original=scene.ic_match_index
    cameras=[];skipped=[]
    scene['_ic_building_cameras']=True
    try:
        for index in range(len(scene.ic_match_views)):
            scene.ic_match_index=index
            select_view(scene,context)
            s=scene.image_construction_match
            try:
                match(s)
                cameras.append(create_camera(scene))
            except ValueError as exc:
                s.status=str(exc)
                skipped.append((scene.ic_match_views[index].name,str(exc)))
            save_view(scene)
    finally:
        del scene['_ic_building_cameras']
        scene.ic_match_index=original
        select_view(scene,context)
    if cameras and auto_setup.can_center(scene.image_construction_match) and scene.image_construction_match.center_project_on_create:
        center_project(scene)
    setup_camera_timeline(scene,cameras)
    message=f'Updated {len(cameras)} of {len(scene.ic_match_views)} cameras.'
    if skipped:message+=' Skipped: '+', '.join(name for name,_ in skipped)+'. Check their guidelines and O/R reference.'
    scene.image_construction_match.status=message
    save_view(scene)
    return cameras,skipped


class IC_OT_match_create(bpy.types.Operator):
    bl_idname='image_construction.match_create'
    bl_label='Create / Update'
    bl_description='Create missing cameras and the requested guide mesh; existing setup updates automatically'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,c):return active(c) and auto_setup.missing(c.scene)
    def execute(self,c):
        try:cameras,skipped=auto_setup.create_missing(c.scene,c)
        except ValueError as exc:self.report({'ERROR'},_ir_iface(str(exc)));return {'CANCELLED'}
        self.report({'WARNING'} if skipped else {'INFO'},_ir_iface(c.scene.image_construction_match.status))
        return {'FINISHED'}


class IC_OT_match_view(bpy.types.Operator):
    bl_idname='image_construction.match_view'
    bl_label='Look Through Camera'
    bl_description='Open the project camera in a 3D viewport; return through the Image Construction workspace'
    @classmethod
    def poll(cls,c):return active(c) and c.scene.image_construction_match.camera is not None
    def execute(self,c):
        camera=c.scene.image_construction_match.camera
        if camera not in c.scene.objects[:]:return {'CANCELLED'}
        c.scene.camera=camera
        # Keep the matching workspace intact and use an existing 3D workspace.
        target=next((w for w in bpy.data.workspaces if not w.get('ir_workspace') and any(a.type=='VIEW_3D' for sc in w.screens for a in sc.areas)),None)
        if target:
            window=c.window;scene=c.scene
            window.workspace=target
            def look():
                window.scene=scene
                for a in window.screen.areas:
                    if a.type=='VIEW_3D':a.spaces.active.region_3d.view_perspective='CAMERA';a.tag_redraw();break
            bpy.app.timers.register(look,first_interval=.1)
        else:
            c.area.type='VIEW_3D';c.area.spaces.active.region_3d.view_perspective='CAMERA'
        return {'FINISHED'}


def handles(s):
    g=guide_values(s);items=[(str(i),(g[2*i],g[2*i+1])) for i in range(guide_count(s))]
    origin,end=origin_sync.points(s)
    if origin is not None:items.append(('O',origin))
    if end is not None:items.append(('R',end))
    items.extend(horizon.handles(s))
    if s.principal_mode=='MANUAL' and not (s.vanishing_mode=='3' and s.lens_mode=='AUTO'):items.append(('P',tuple(s.principal)))
    return items


def point_at_depth(r,uv,depth):
    ray=Vector(((uv[0]*r['width']-r['principal'][0])/r['focal_px'],((1-uv[1])*r['height']-r['principal'][1])/r['focal_px'],1))
    return Vector(r['center'])+Matrix(r['world_to_camera']).transposed()@(ray*depth)


def viewer_unit(s,r):
    return s.preview_unit or .5


def axis_drag_placement(r,key,uv):
    rotation=Matrix(r['world_to_camera']);center=Vector(r['center'])
    ray=rotation.transposed()@Vector(((uv[0]*r['width']-r['principal'][0])/r['focal_px'],((1-uv[1])*r['height']-r['principal'][1])/r['focal_px'],1))
    ray.normalize();axis=Vector(tuple(float(i=='XYZ'.index(key)) for i in range(3)))
    dot=ray.dot(axis);denom=1-dot*dot
    if denom<1e-8:return None
    distance=(-center.dot(ray)+center.dot(axis)*dot)/denom
    position=axis*(center.dot(axis)+distance*dot)
    depth=(rotation@(position-center)).z
    if distance<=0 or depth<=.001:return None
    return position,depth


def origin_axes(s):
    r=origin_sync.display_result(s)
    if not r:return []
    origin=project(r,[0,0,0]);length=viewer_unit(s,r)
    if origin is None:return []
    axes=[]
    for axis in range(3):
        # The reference ring replaces this origin-axis arrow. Its length is
        # controlled by dragging R, independently of the other arrow lengths.
        if 'XYZ'[axis]==s.reference_axis[-1]:continue
        end=[0,0,0];end[axis]=length;p=project(r,end)
        if p is not None:axes.append(('XYZ'[axis],origin,p))
    return axes


def gizmo_hit(s,view,x,y,radius):
    point=Vector((x,y));center=Vector(view.view_to_region(*s.origin,clip=False))
    if (point-center).length<=radius:return 'O',None
    candidates=[]
    for key,start,end in origin_axes(s):
        a=Vector(view.view_to_region(*start,clip=False));b=Vector(view.view_to_region(*end,clip=False));d=b-a
        if d.length<radius:continue
        t=max(0,min(1,(point-a).dot(d)/d.length_squared))
        distance=(point-(a+t*d)).length
        if distance<=radius:candidates.append((distance,key,d.normalized()))
    if not candidates:return None,None
    _,key,direction=min(candidates,key=lambda item:item[0])
    return key,direction


def locked_guide_endpoint(guides,index,view,mouse,image_size):
    """Slide on the original screen-space line without collapsing or reversing it."""
    anchor=Vector(guides[2*(index^1):2*(index^1)+2])
    endpoint=Vector(guides[2*index:2*index+2])
    # Use floating-point view coordinates so pixel rounding cannot rotate the line.
    zero=Vector(view.region_to_view(0,0));one=Vector(view.region_to_view(1,1))
    scale=one-zero
    direction=Vector(((endpoint.x-anchor.x)/scale.x,(endpoint.y-anchor.y)/scale.y))
    length=direction.length
    if length<1e-8:return tuple(endpoint)
    uv=Vector(view.region_to_view(*mouse))
    delta=Vector(((uv.x-anchor.x)/scale.x,(uv.y-anchor.y)/scale.y))
    image_length=Vector(((endpoint.x-anchor.x)*image_size[0],(endpoint.y-anchor.y)*image_size[1])).length
    minimum=max(9.0,9.0*length/max(image_length,1e-8))
    distance=max(min(minimum,length),delta.dot(direction)/length)
    return tuple(anchor+(endpoint-anchor)*(distance/length))


class IC_OT_match_drag(bpy.types.Operator):
    bl_idname='image_construction.match_drag'
    bl_label='Move Perspective Guide'
    bl_options={'UNDO','BLOCKING'}
    @classmethod
    def poll(cls,c):return canvas(c) and c.scene.image_construction_match.image is not None and c.scene.image_construction_match.show_guides
    def invoke(self,c,event):
        from .workflow import canvas_bounds
        left,right=canvas_bounds(c.area,c.region)
        x=event.mouse_x-c.region.x;y=event.mouse_y-c.region.y
        if not left<=x<=right:return {'PASS_THROUGH'}
        s=c.scene.image_construction_match;view=c.region.view2d
        self.before_roll=s.roll
        from .thumbnails import click
        if click(c,event):return {'FINISHED'}
        if event.alt or event.oskey:return {'PASS_THROUGH'}
        key,direction=None,None
        self.gizmo=key is not None
        if self.gizmo:
            self.key=key;self.direction=direction;self.scene=c.scene;self.area=c.area
            self.base_match=result(s);self.before_depth=s.depth;self.before_unit=s.preview_unit;self.before_anchor=s.origin_anchor
            remember_origin(s)
            if self.base_match:s.preview_unit=viewer_unit(s,self.base_match)
            self.last_mouse=Vector((x,y));self.gizmo_position=Vector(view.view_to_region(*s.origin,clip=False))
            self.before=(tuple(guide_values(s)),tuple(s.origin),tuple(s.principal),tuple(s.reference_end),s.reference_span)
            from . import interaction_hints
            interaction_hints.drag(c,'Move Origin '+key+' | Shift: Fine | Release LMB: Confirm | Esc / RMB: Cancel')
            c.window_manager.modal_handler_add(self);return {'RUNNING_MODAL'}
        if event.ctrl:return {'PASS_THROUGH'}
        points=handles(s)
        if s.drag_target!='ALL':points=[(key,p) for key,p in points if ((key.isdigit() or key.startswith('H')) if s.drag_target=='GUIDES' else key=={'ORIGIN':'O','PRINCIPAL':'P','REFERENCE':'R'}.get(s.drag_target))]
        if not points:return {'PASS_THROUGH'}
        candidates=[(math.hypot(px-x,py-y),key) for key,p in points for px,py in [view.view_to_region(*p,clip=False)]]
        distance,key=min(candidates)
        if event.shift and not key.startswith('H'):return {'PASS_THROUGH'}
        if distance>appearance.hit_radius(s):return {'PASS_THROUGH'}
        self.key=key;self.scene=c.scene;self.area=c.area
        self.before_roll=s.roll
        self.horizon_mouse=Vector(view.region_to_view(x,y))
        self.horizon_uv=Vector(dict(points)[key])
        self.before_anchor=s.origin_anchor
        if key=='O':remember_origin(s)
        self.before=(tuple(guide_values(s)),tuple(s.origin),tuple(s.principal),tuple(s.reference_end),s.reference_span)
        from . import interaction_hints
        interaction_hints.drag(c,('Resize Guideline' if s.lock_guidelines and self.key.isdigit() else 'Move '+self.key)+' | Release LMB: Confirm | Esc / RMB: Cancel')
        c.window_manager.modal_handler_add(self);return {'RUNNING_MODAL'}
    def modal(self,c,event):
        from . import interaction_hints
        s=self.scene.image_construction_match
        if self.gizmo:interaction_hints.drag(c,'Move Origin '+self.key+(' (Fine)' if event.shift else ''))
        if c.scene!=self.scene or c.area!=self.area or event.type in {'ESC','RIGHTMOUSE'}:
            _changing.add(s.as_pointer())
            try:
                values,s.origin,s.principal,s.reference_end,s.reference_span=self.before
                set_guide_values(s,values)
                if not self.gizmo:s.roll=self.before_roll
            finally:_changing.discard(s.as_pointer())
            changed(s,c)
            if not self.gizmo:s.origin_anchor=self.before_anchor
            if self.gizmo:s.depth=self.before_depth;s.preview_unit=self.before_unit;s.origin_anchor=self.before_anchor
            interaction_hints.finish(c);self.area.tag_redraw();return {'CANCELLED'}
        if event.type=='MOUSEMOVE' or event.type=='LEFTMOUSE' and event.value=='RELEASE':
            if self.gizmo:
                mouse=Vector((event.mouse_x-c.region.x,event.mouse_y-c.region.y))
                delta=mouse-self.last_mouse;self.last_mouse=mouse
                if self.direction is not None:delta=self.direction*delta.dot(self.direction)
                self.gizmo_position+=delta*(.1 if event.shift else 1)
                uv=c.region.view2d.region_to_view(*self.gizmo_position)
                if self.direction is not None and self.base_match:
                    placement=axis_drag_placement(self.base_match,self.key,uv)
                    if placement is not None:
                        position,depth=placement
                        try:translate_origin(s,self.base_match,position)
                        except ValueError:pass
                elif self.base_match:
                    r=self.base_match
                    ray=Vector(((uv[0]*r['width']-r['principal'][0])/r['focal_px'],((1-uv[1])*r['height']-r['principal'][1])/r['focal_px'],1))
                    position=Vector(r['center'])+Matrix(r['world_to_camera']).transposed()@(ray*(-(Matrix(r['world_to_camera'])@Vector(r['center'])).z))
                    try:translate_origin(s,r,position)
                    except ValueError:pass
                else:s.origin=uv
                c.area.tag_redraw()
                if event.type=='LEFTMOUSE':
                    current=(tuple(guide_values(s)),tuple(s.origin),tuple(s.principal),tuple(s.reference_end),s.reference_span)
                    if current!=self.before or s.roll!=self.before_roll:
                        from .pm_images import lock_calibrated_canvas
                        lock_calibrated_canvas(s)
                    interaction_hints.finish(c);return {'FINISHED'}
                return {'RUNNING_MODAL'}
            p=c.region.view2d.region_to_view(event.mouse_x-c.region.x,event.mouse_y-c.region.y)
            p=tuple(max(-2,min(3,v)) for v in p)
            if self.key.startswith('H'):
                mouse=Vector(c.region.view2d.region_to_view(event.mouse_x-c.region.x,event.mouse_y-c.region.y))
                self.horizon_uv+=(mouse-self.horizon_mouse)*(.1 if event.shift else 1)
                self.horizon_mouse=mouse
                horizon.move(s,self.horizon_uv)
            elif self.key.isdigit():
                g=guide_values(s);i=int(self.key)
                if s.lock_guidelines:p=locked_guide_endpoint(self.before[0],i,c.region.view2d,(event.mouse_x-c.region.x,event.mouse_y-c.region.y),s.image.size)
                g[2*i:2*i+2]=p;set_guide_values(s,g)
            elif self.key=='R':
                try:origin_sync.move_reference(s,p)
                except ValueError:pass
            elif self.key=='O':
                try:origin_sync.move_origin(s,p)
                except ValueError:pass
            else:s.principal=p
            c.area.tag_redraw()
            if event.type=='LEFTMOUSE':
                current=(tuple(guide_values(s)),tuple(s.origin),tuple(s.principal),tuple(s.reference_end),s.reference_span)
                if current!=self.before or s.roll!=self.before_roll:
                    from .pm_images import lock_calibrated_canvas
                    lock_calibrated_canvas(s)
                interaction_hints.finish(c);return {'FINISHED'}
        return {'RUNNING_MODAL'}


def clipped_guide(a,b,bounds):
    """Clip an infinite guide to the canvas, including offscreen vanishing points."""
    low,high=-math.inf,math.inf
    for start,delta,minimum,maximum in zip(a,(b[0]-a[0],b[1]-a[1]),bounds[:2],bounds[2:]):
        if abs(delta)<1e-10:
            if not minimum<=start<=maximum:return None
        else:
            enter,leave=sorted(((minimum-start)/delta,(maximum-start)/delta))
            low=max(low,enter);high=min(high,leave)
    if low>high or not math.isfinite(low) or not math.isfinite(high):return None
    return [(a[0]+t*(b[0]-a[0]),a[1]+t*(b[1]-a[1])) for t in (low,high)]


def viewer_faces(s,r):
    faces=viewer_faces_positive(s,r)
    if s.extend_from_origin and s.preview in {'PLANE','CUBE'}:
        signs=[-1 if negative else 1 for negative in s.guide_negative]
        return [([Vector(tuple(p[i]*signs[i] for i in range(3))) for p in points],floor) for points,floor in faces]
    return faces


def viewer_faces_positive(s,r):
    from .orientation_preview import solid_faces
    if s.preview=='OFF':return []
    normal=next(i for i in range(3) if 'XYZ'[i] not in s.viewer_plane)
    planar=['XYZ'.index(axis) for axis in s.viewer_plane]
    radius=viewer_unit(s,r)
    ground=dict(center=[0,0,0],normal=normal,planar=planar,radius=radius)
    if s.preview in {'CUBE','CYLINDER'}:
        return solid_faces(ground,s.preview,s.preview_size,s.preview_height,s.preview_length,s.preview_width,guide_floor_center(s,False))
    center=Vector((0,0,0));i,j=planar
    center=guide_floor_center(s,False)
    points=[]
    for u,v in ((-1,-1),(1,-1),(1,1),(-1,1)):
        p=center.copy();p[i]+=u*radius*s.preview_size;p[j]+=v*radius*s.preview_size;points.append(p)
    return [(points,True)]


def viewer_polygon(r,points,zero,scale,bounds):
    from .orientation_preview import clip_polygon
    rotation=Matrix(r['world_to_camera']);center=Vector(r['center'])
    camera=clip_polygon([rotation@(Vector(p)-center) for p in points],2,.0001,True)
    screen=[Vector((zero[0]+(p.x/p.z*r['focal_px']+r['principal'][0])/r['width']*scale[0],zero[1]+(1-(p.y/p.z*r['focal_px']+r['principal'][1])/r['height'])*scale[1])) for p in camera]
    for axis,limit,above in ((0,bounds[0],True),(1,bounds[1],True),(0,bounds[2],False),(1,bounds[3],False)):
        screen=clip_polygon(screen,axis,limit,above)
    return screen


def preview_edges(kind,size):
    if kind=='BOX':
        vertices=[(x*size,y*size,z*size) for x in (0,1) for y in (0,1) for z in (0,1)]
        return [(a,b) for i,a in enumerate(vertices) for b in vertices[i+1:] if sum(x!=y for x,y in zip(a,b))==1]
    if kind not in ('XY','XZ','YZ'):return []
    axes=['XYZ'.index(a) for a in kind];edges=[]
    for fixed,moving in (axes,axes[::-1]):
        for i in range(-5,6):
            a=[0.,0.,0.];b=a.copy();a[fixed]=b[fixed]=i*size/5
            a[moving]=-size;b[moving]=size;edges.append((a,b))
    return edges


def preview_segment(r,a,b,screen_origin,screen_scale,bounds):
    # Clip in camera space first, then in screen space: no giant offscreen vertices.
    rotation=Matrix(r['world_to_camera']);center=Vector(r['center'])
    a=rotation@(Vector(a)-center);b=rotation@(Vector(b)-center);near=.0001
    if a.z<near and b.z<near:return None
    if a.z<near:a=a.lerp(b,(near-a.z)/(b.z-a.z))
    if b.z<near:b=b.lerp(a,(near-b.z)/(a.z-b.z))
    def screen(q):
        u=(q.x/q.z*r['focal_px']+r['principal'][0])/r['width']
        v=1-(q.y/q.z*r['focal_px']+r['principal'][1])/r['height']
        return (screen_origin[0]+u*screen_scale[0],screen_origin[1]+v*screen_scale[1])
    a,b=screen(a),screen(b);low,high=0.,1.
    for start,delta,minimum,maximum in zip(a,(b[0]-a[0],b[1]-a[1]),bounds[:2],bounds[2:]):
        if abs(delta)<1e-10:
            if not minimum<=start<=maximum:return None
        else:
            enter,leave=sorted(((minimum-start)/delta,(maximum-start)/delta))
            low=max(low,enter);high=min(high,leave)
    if low>high:return None
    return [(a[0]+t*(b[0]-a[0]),a[1]+t*(b[1]-a[1])) for t in (low,high)]


def draw():
    c=bpy.context
    if not canvas(c):return
    s=c.scene.image_construction_match
    if not s.image:return
    from .addon import contrast_lines,contrast_label
    shader=gpu.shader.from_builtin('UNIFORM_COLOR');view=c.region.view2d
    def screen(p):return view.view_to_region(*p,clip=False)
    def line(a,b,color):appearance.line(shader,screen(a),screen(b),color,s)
    g=guide_values(s);points=[g[i:i+2] for i in range(0,2*guide_count(s),2)]
    blend=gpu.state.blend_get()
    try:
        gpu.state.blend_set('ALPHA')
        if s.image_opacity<1:
            from .workflow import canvas_bounds
            left,right=canvas_bounds(c.area,c.region)
            x0,y0=screen((0,0));x1,y1=screen((1,1))
            x0=max(left,x0);x1=min(right,x1);y0=max(0,y0);y1=min(c.region.height,y1)
            if x1>x0 and y1>y0:
                background=c.preferences.themes[0].image_editor.space.back
                shader.bind();shader.uniform_float('color',(*background[:3],1-s.image_opacity))
                batch_for_shader(shader,'TRIS',{'pos':[(x0,y0),(x1,y0),(x1,y1),(x0,y0),(x1,y1),(x0,y1)]}).draw(shader)
        if not s.show_guides:return
        r=result(s)
        from .workflow import canvas_bounds
        left,right=canvas_bounds(c.area,c.region)
        from .guide_extensions import extensions
        old_width=gpu.state.line_width_get()
        try:
            gpu.state.line_width_set(1.0)
            projected=[screen(p) for p in points]
            for i,segment in extensions(projected,(left,0,right,c.region.height)):
                color=COLORS['XYZ'.index(guide_axis(s,i))]
                appearance.line(shader,segment[0],segment[1],(*color[:3],.24),s,extension=True)
        finally:gpu.state.line_width_set(old_width)
        if r and s.preview!='OFF':
            from .workflow import canvas_bounds
            left,right=canvas_bounds(c.area,c.region)
            zero=screen((0,0));one=screen((1,1));scale=(one[0]-zero[0],one[1]-zero[1])
            rotation=Matrix(r['world_to_camera']);center=Vector(r['center'])
            faces=viewer_faces(s,r)
            faces.sort(key=lambda face:sum((rotation@(p-center)).z for p in face[0])/len(face[0]),reverse=True)
            for face_points,contact in faces:
                polygon=viewer_polygon(r,face_points,zero,scale,(left,0,right,c.region.height))
                if len(polygon)<3:continue
                solid=s.preview in {'CUBE','CYLINDER'}
                color=(1,.6,.12) if contact and solid else (.25,.7,1)
                alpha=s.preview_opacity*((1.7 if contact else .55) if solid else 1)
                shader.bind();shader.uniform_float('color',(*color,min(1,alpha)))
                batch_for_shader(shader,'TRI_FAN',{'pos':polygon}).draw(shader)
                if contact or s.preview!='CYLINDER' or len(face_points)>4:
                    shader.uniform_float('color',(*color,.7 if contact and solid else .45))
                    batch_for_shader(shader,'LINE_STRIP',{'pos':polygon+[polygon[0]]}).draw(shader)
        horizon.draw(s,view,c.region)
        for i in range(0,guide_count(s),2):line(points[i],points[i+1],COLORS['XYZ'.index(guide_axis(s,i))])
        try:
            origin,endpoint=origin_sync.points(s);color=COLORS['XYZ'.index(s.reference_axis[-1])]
            if origin is not None and endpoint is not None:line(origin,endpoint,color)
        except ValueError:pass
        for key,p in handles(s):
            x,y=screen(p)
            color=COLORS['XYZ'.index(guide_axis(s,int(key)))] if key.isdigit() else (1,.85,.2,1)
            padding=appearance.handle(shader,x,y,color,key,s)
            label=(('ABC'[int(key)//4])+str(int(key)%4+1)) if key.isdigit() else key
            contrast_label(x+padding,y+padding,color,label)
        appearance.draw_origin(shader,s,view)
    finally:gpu.state.blend_set(blend)


def has_origin_position_offset(s):
    return any(abs(value)>1e-6 for value in (s.project_offset_x,s.project_offset_y,s.floor_height_offset))


class IC_OT_origin_offset_warning(bpy.types.Operator):
    bl_idname='image_construction.origin_offset_warning'
    bl_label='Origin Offset Detected'
    bl_description='Origin offset detected. Check Origin Position values'
    @classmethod
    def poll(cls,c):return active(c) and has_origin_position_offset(c.scene.image_construction_match)
    def invoke(self,c,event):return c.window_manager.invoke_popup(self,width=360)
    def draw(self,c):
        from .addon import wrapped
        self.layout.label(text='Origin offset detected',icon='ERROR')
        wrapped(self.layout,'The guide mesh may not extend from the origin because offset values are applied. Check Origin Position values.',46)
    def execute(self,c):return {'FINISHED'}


def draw_panel(self,c,part=None):
    from .ui import section as boxed_section
    def section(layout,s,prop,title,main=False,**kwargs):
        if main and part is not None:return layout.column() if prop==part else None
        return boxed_section(layout,s,prop,title,main=main,**kwargs)
    s=c.scene.image_construction_match;layout=self.layout
    box=section(layout,s,'open_image','1. Images',main=True)
    if box:
        box.operator('image_construction.match_import',text='Add Image(s)',icon='ADD')
        from . import phone
        phone.draw(box,c)
        from .relink import draw_recovery
        draw_recovery(box,c)
        if c.scene.ic_match_views:
            from .pm_list import draw_list
            draw_list(box,c)
        elif s.image:box.label(text=s.image.name,icon='IMAGE_DATA')
        if len(c.scene.ic_match_views)>1:
            from .pm_images import pending
            if pending(c.scene):box.operator('image_construction.match_canvas',icon='IMAGE_DATA')
            strip=c.scene.image_reconstruction
            box.prop(strip,'show_thumbnails')
            if strip.show_thumbnails:
                box.row(align=True).prop(strip,'thumbnail_orientation',expand=True)
                box.operator('image_reconstruction.thumbnail_reset',icon='LOOP_BACK')
        if s.image:
            box.prop(s,'image_opacity',slider=True)
    box=section(layout,s,'open_guides','2. Perspective Guides',main=True)
    if box:
        box.enabled=s.image is not None
        appearance.draw_panel(box,s)
        box.prop(s,'vanishing_mode')
        box.prop(s,'signed_a');box.prop(s,'signed_b',text=_ir_iface('Up Axis' if s.vanishing_mode=='1' else 'Axis B'))
        if s.vanishing_mode=='3':
            box.prop(s,'signed_c')
        if s.vanishing_mode=='1':
            box.label(text='Single image · Known focal length')
            box.prop(s,'roll')
        box.prop(s,'show_guides')
        if s.vanishing_mode!='1':box.prop(s,'lens_mode')
        if s.lens_mode=='FIXED' or s.vanishing_mode=='1':
            box.prop(s,'lens')
            if s.lens_source:
                from .addon import wrapped
                wrapped(box,s.lens_source,max(22,int(c.region.width/8)))
        try:
            live=solve(orientation_payload(s))
            box.label(text=_ir_iface(f"Focal Length: {live['lens_mm']/s.lens_canvas_factor:.2f} mm"))
            if s.vanishing_mode=='3' and s.lens_mode=='AUTO':box.label(text='Principal point calculated from guides')
        except ValueError:box.label(text='Focal Length: — (adjust guides)')
        r=result(s);diagnostic=r.get('lens_sensitivity') if r else None
        if diagnostic and diagnostic['unstable']:
            from .addon import wrapped
            warning=box.box();warning.alert=True
            warning.label(text='Automatic Lens Is Sensitive',icon='ERROR')
            wrapped(warning,'Small guide-placement changes strongly affect the lens. Use a known lens or clearer converging edges.',max(22,int(c.region.width/7.5)))
        box.prop(s,'drag_target')
        if not (s.vanishing_mode=='3' and s.lens_mode=='AUTO'):box.prop(s,'principal_mode')
        box.prop(s,'lock_guidelines',text='Lock Guidelines',toggle=True,icon='LOCKED' if s.lock_guidelines else 'UNLOCKED')
        box.operator('image_construction.match_reset',icon='LOOP_BACK')
        box.label(text='Floor Plane')
        box.row(align=True).prop(s,'viewer_plane',expand=True)
        box.prop(s,'show_preview')
        if s.preview in {'PLANE','CUBE'}:
            origin_row=box.row(align=True)
            origin_row.alignment='LEFT'
            origin_row.prop(s,'extend_from_origin')
            if s.extend_from_origin and has_origin_position_offset(s):
                warning=origin_row.row(align=True);warning.alert=True
                warning.operator('image_construction.origin_offset_warning',text='Offsets Detected',icon='ERROR',emboss=False)
        if s.preview!='OFF':
            shapes=box.row(align=True)
            for shape in ('PLANE','CUBE','CYLINDER'):shapes.prop_enum(s,'preview',shape)
            box.prop(s,'preview_opacity')
            if s.preview=='CUBE':
                dimensions=box.row(align=True);dimensions.prop(s,'guide_length',text=_ir_iface(s.viewer_plane[0]+' Size'));dimensions.prop(s,'guide_width',text=_ir_iface(s.viewer_plane[1]+' Size'))
            else:box.prop(s,'guide_size',text=_ir_iface('Diameter' if s.preview=='CYLINDER' else 'Size'))
            if s.preview in {'CUBE','CYLINDER'}:box.prop(s,'guide_height',text=_ir_iface(next(axis for axis in 'XYZ' if axis not in s.viewer_plane)+' Size'))
            offsets=box.row(align=True);offsets.enabled=not (s.extend_from_origin and s.preview in {'PLANE','CUBE'})
            for axis in s.viewer_plane:offsets.prop(s,'preview_offset',index='XYZ'.index(axis),text=_ir_iface(axis+' Offset'))
    box=section(layout,s,'open_origin','3. Origin And Scale',main=True)
    if box:
        box.enabled=s.image is not None
        from .addon import wrapped
        width=max(22,int(c.region.width/10))
        if sum(view.image is not None for view in c.scene.ic_match_views)>1:
            wrapped(box,'Place O on the same physical corner in every image. Slide R to the same endpoint along the chosen axis.',width)
        box.label(text='Set Scale from O to R Axis Along:')
        box.prop(s,'reference_axis',text='')
        box.prop(s,'reference_length')
        auto_setup.draw_translation(box,s)
        if not result(s):
            warning=box.row();warning.alert=True;warning.label(text='Check reference placement',icon='ERROR')
    box=section(layout,s,'open_camera','4. Match Camera',main=True)
    if box:
        r=result(s)
        if r:box.label(text=_ir_iface(f"Matched Lens: {r['lens_mm']:.2f} mm"))
        if s.camera and not r:
            notice=box.row();notice.alert=True;notice.label(text='Check guides. Last valid camera retained.',icon='ERROR')
        mesh_option=box.row();mesh_option.enabled=s.preview!='OFF'
        mesh_option.prop(s,'import_guide_mesh')
        if s.import_guide_mesh or auto_setup.guide_ok(s):
            row=box.row()
            row.enabled=(s.import_guide_mesh and s.preview!='OFF') if not auto_setup.guide_ok(s) else auto_setup.can_center(s)
            row.prop(s,'center_project_on_create')
        box.operator('image_construction.match_create',text=_ir_iface(auto_setup.action_label(c.scene)),icon='CAMERA_DATA')
        box.operator('image_construction.match_view',icon='VIEW_CAMERA')
        if s.status:
            from .addon import wrapped
            wrapped(box,s.status,max(22,int(c.region.width/7.5)))



CLASSES=(appearance.IC_OT_reset_axes_appearance,IC_OT_origin_offset_warning,ICMatchSettings,ICMatchView,IC_UL_match_views,IC_OT_match_remove_view,IC_OT_origin_position_reset,IC_OT_match_import,IC_OT_match_reset,IC_OT_match_solve,IC_OT_match_create,IC_OT_match_view,IC_OT_match_drag,IC_OT_match_center_project)
@bpy.app.handlers.persistent
def refresh_matches(_=None):
    for scene in bpy.data.scenes:
        s=scene.image_construction_match
        s.live_guiding=False
        if s.preview in {'XZ','YZ'}:
            s.viewer_plane=s.preview;s.preview='PLANE'
        if s.image:changed(s,None)
        ensure_views(scene)


def register():
    from . import pm_images
    pm_images.register()
    global _handler
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.Scene.image_construction_match=PointerProperty(type=ICMatchSettings)
    bpy.types.Scene.ic_match_views=CollectionProperty(type=ICMatchView)
    bpy.types.Scene.ic_match_loaded=IntProperty(default=-1)
    bpy.types.Scene.ic_match_index=IntProperty(default=0,update=select_view)
    bpy.app.handlers.load_post.append(refresh_matches)
    # Registration runs under Blender RestrictBlend; scene access must wait.
    bpy.app.timers.register(refresh_matches,first_interval=.1)
    _handler=bpy.types.SpaceImageEditor.draw_handler_add(draw,(),'WINDOW','POST_PIXEL')
    from . import interaction_hints
    interaction_hints.register()
    from . import live_guides
    live_guides.register()
    config=bpy.context.window_manager.keyconfigs.addon
    if config:
        for name in ('Image','Image Editor Tool: Sample'):
            km=config.keymaps.new(name=name,space_type='IMAGE_EDITOR')
            for modifiers in ({},{'ctrl':True},{'ctrl':True,'shift':True},{'shift':True}):
                item=km.keymap_items.new('image_construction.match_drag','LEFTMOUSE','PRESS',head=True,**modifiers);_keymaps.append((km,item))
def unregister():
    from . import live_guides
    live_guides.unregister()
    from . import pm_images
    pm_images.unregister()
    from . import interaction_hints
    interaction_hints.unregister()
    global _handler
    if _handler is not None:bpy.types.SpaceImageEditor.draw_handler_remove(_handler,'WINDOW');_handler=None
    for km,item in _keymaps:km.keymap_items.remove(item)
    _keymaps.clear()
    if bpy.app.timers.is_registered(refresh_matches):bpy.app.timers.unregister(refresh_matches)
    if refresh_matches in bpy.app.handlers.load_post:bpy.app.handlers.load_post.remove(refresh_matches)
    del bpy.types.Scene.ic_match_index
    del bpy.types.Scene.ic_match_loaded
    del bpy.types.Scene.ic_match_views
    del bpy.types.Scene.image_construction_match
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)




