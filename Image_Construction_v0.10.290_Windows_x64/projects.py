"""Named, scene-backed projects. Closing never deletes reconstruction data."""
from .i18n import iface as _ir_iface
import zlib
import uuid
import re
import bpy
from bpy.props import StringProperty,EnumProperty

_items=[]
_item_history=[]
_signature=None
_pending=set()

MODE_ITEMS=(
    ('PERSPECTIVE','Perspective Match','Match image cameras with perspective guides and shared origin and scale'),
    ('RECONSTRUCTION','Reconstruction','Multiple images with matching markers'),
)

def mode(scene):
    return scene.get('ir_project_mode','RECONSTRUCTION') if scene else 'RECONSTRUCTION'

def mode_label(scene):
    return 'Perspective Match' if mode(scene)=='PERSPECTIVE' else 'Reconstruction'

def is_project(scene):
    if not scene or not hasattr(scene,'image_reconstruction'):return False
    s=scene.image_reconstruction
    return bool(scene.get('ir_project') or s.images or s.points or s.solution)

def is_active(scene):
    return is_project(scene) and not scene.get('ir_project_closed',False)

def projects():return [s for s in bpy.data.scenes if is_project(s)]

def next_project_name():
    numbers=[int(match.group(1)) for scene in bpy.data.scenes
             if (match:=re.fullmatch(r'ImageRecon_(\d+)',scene.name))]
    return f'ImageRecon_{max(numbers,default=0)+1:02d}'

def choices(self,context):
    global _items,_signature
    scenes=projects()
    signature=tuple((scene.as_pointer(),scene.name) for scene in scenes)
    if signature==_signature:return _items
    # Keep enum strings alive. Scene pointer-derived values remain stable during
    # this session, including project renaming; the getter persists no enum ID.
    _items=[('NONE','No active project','Choose a project or create one',0)]
    used={0}
    for scene in scenes:
        value=zlib.crc32(str(scene.as_pointer()).encode())&0x7fffffff
        while value in used:value=(value+1)&0x7fffffff
        used.add(value)
        _items.append(('SCENE_'+str(scene.as_pointer()),scene.name,'Switch to this project and its scene',value))
    _signature=signature
    _item_history.append(_items)
    return _items

def choice_get(self):
    items=choices(self,None)
    return next((item[3] for item in items if item[0]=='SCENE_'+str(self.as_pointer())),0) if is_active(self) else 0

def choice_set(self,value):
    item=next((item for item in choices(self,None) if item[3]==value),None)
    if not item:return
    if value==0:
        close(bpy.context)
    else:
        scene=next((s for s in projects() if item[0]=='SCENE_'+str(s.as_pointer())),None)
        if scene:activate(bpy.context,scene)

def refresh_images(context,scene=None):
    image=None
    if scene and is_active(scene):
        s=scene.image_reconstruction
        if mode(scene)=='PERSPECTIVE':image=scene.image_construction_match.image
        elif s.images:image=s.images[min(s.image_index,len(s.images)-1)].image
    if context.window:
        for area in context.window.screen.areas:
            if area.type=='IMAGE_EDITOR':
                if scene and is_active(scene):area.spaces.active.mode='VIEW'
                area.spaces.active.image=image;area.tag_redraw()

def activate(context,scene):
    scene['ir_project']=True;scene['ir_project_closed']=False
    scene.use_fake_user=True
    context.window.scene=scene
    refresh_images(context,scene)

def close(context):
    if is_project(context.scene):
        context.scene['ir_project_closed']=True
        context.scene.use_fake_user=True
    refresh_images(context)

class IR_OT_project_new(bpy.types.Operator):
    bl_idname='image_reconstruction.project_new'
    bl_label='Create New Project'
    bl_description='Choose a fixed project mode and create a named project; existing projects are kept'
    bl_options={'REGISTER','UNDO'}
    name:StringProperty(name='Project Name',default='',options={'SKIP_SAVE'})
    project_mode:EnumProperty(name='Mode',items=MODE_ITEMS,default='PERSPECTIVE')
    def invoke(self,context,event):
        self.project_mode='PERSPECTIVE'
        if not self.properties.is_property_set('name'):self.name=next_project_name()
        return context.window_manager.invoke_props_dialog(self,width=470,confirm_text='Create Project')
    def draw(self,context):
        layout=self.layout
        layout.prop(self,'name')
        layout.separator()
        layout.prop(self,'project_mode',expand=True)
        box=layout.box()
        if self.project_mode=='PERSPECTIVE':
            box.label(text='One Or More Images',icon='IMAGE_DATA')
            box.label(text='Match a camera for each image using axis guidelines.')
        else:
            box.label(text='Multiple Images',icon='CAMERA_DATA')
            box.label(text='Solve Cameras And 3D Markers From Multiple Images Of The Same Subject.')
        layout.separator()
        notice=layout.box().column(align=True)
        notice.label(text='NB: Creating the project locks its mode.',icon='INFO')
        notice.label(text='To use another mode, create another project.')
        notice.label(text='The current project will be kept in its own scene.')
        notice.label(text='The new project will open in a separate scene.')
    def execute(self,context):
        name=self.name.strip() if self.properties.is_property_set('name') else next_project_name()
        if not name:self.report({'ERROR'},_ir_iface('Enter a project name.'));return {'CANCELLED'}
        previous=context.scene
        if is_project(previous):previous.use_fake_user=True
        scene=bpy.data.scenes.new(name)
        scene.image_construction_fine.floor_fields_independent=True
        scene['ir_project_mode']=self.project_mode
        scene.unit_settings.system=previous.unit_settings.system
        scene.unit_settings.scale_length=previous.unit_settings.scale_length
        activate(context,scene)
        return {'FINISHED'}

class IR_OT_project_close(bpy.types.Operator):
    bl_idname='image_reconstruction.project_close'
    bl_label='Close Active Project'
    bl_description='Hide this project without deleting it; reopen it from the project selector'
    @classmethod
    def poll(cls,context):return is_active(context.scene)
    def execute(self,context):close(context);return {'FINISHED'}

class IR_OT_project_select(bpy.types.Operator):
    bl_idname='image_reconstruction.project_select'
    bl_label='Open Project'
    bl_description='Switch to this project scene, including its objects, cameras, images and settings'
    scene_name:StringProperty(options={'HIDDEN'})
    def execute(self,context):
        scene=bpy.data.scenes.get(self.scene_name)
        if not is_project(scene):
            self.report({'ERROR'},_ir_iface('This project is no longer available.'));return {'CANCELLED'}
        activate(context,scene)
        return {'FINISHED'}

class IR_MT_project_select(bpy.types.Menu):
    bl_label='Projects'
    bl_idname='IR_MT_project_select'
    def draw(self,context):
        for scene in projects():
            op=self.layout.operator('image_reconstruction.project_select',text=scene.name,
                icon='CHECKMARK' if scene==context.scene and is_active(scene) else 'SCENE_DATA')
            op.scene_name=scene.name

def duplicate_name(scene):
    match=re.fullmatch(r'(.*?)[_.](\d+)',scene.name)
    prefix=match.group(1) if match else scene.name
    pattern=re.compile(re.escape(prefix)+r'[_.](\d+)')
    numbers=[int(m.group(1)) for other in bpy.data.scenes if (m:=pattern.fullmatch(other.name))]
    return f'{prefix}_{max(numbers,default=0)+1:02d}'


class IR_OT_project_duplicate(bpy.types.Operator):
    bl_idname='image_reconstruction.project_duplicate'
    bl_label='Duplicate Project'
    bl_description='Create an independent copy of this project and its scene, then activate the copy'
    bl_options={'REGISTER','UNDO'}
    name:StringProperty(name='Project Name',options={'SKIP_SAVE'})
    @classmethod
    def poll(cls,context):
        from .addon import _jobs
        return bool(context.window and is_active(context.scene)) and not any(j['thread'].is_alive() for j in _jobs)
    def invoke(self,context,event):
        self.name=duplicate_name(context.scene)
        return context.window_manager.invoke_props_dialog(self,width=430,confirm_text='Duplicate Project')
    def draw(self,context):
        self.layout.label(text='Duplicate this project?',icon='DUPLICATE')
        self.layout.prop(self,'name')
        self.layout.label(text='The original project will remain unchanged.')
    def execute(self,context):
        name=self.name.strip() if self.properties.is_property_set('name') else duplicate_name(context.scene)
        if not name:
            self.report({'ERROR'},_ir_iface('Enter a project name.'));return {'CANCELLED'}
        if name in bpy.data.scenes:
            self.report({'ERROR'},_ir_iface('A scene or project already uses that name. Choose another name.'));return {'CANCELLED'}
        # FULL_COPY duplicates objects, collections, camera bindings and custom
        # reconstruction properties instead of linking editable scene objects.
        original=context.scene
        bpy.ops.scene.new(type='FULL_COPY')
        duplicate=context.scene
        if duplicate==original:return {'CANCELLED'}
        duplicate.name=name
        old_session=duplicate.image_reconstruction.session_id
        new_session=uuid.uuid4().hex
        duplicate.image_reconstruction.session_id=new_session
        if old_session:
            for collection in duplicate.collection.children_recursive:
                if collection.get('ir_session')==old_session:collection['ir_session']=new_session
            for obj in duplicate.objects:
                if obj.get('ir_session')==old_session:obj['ir_session']=new_session
        activate(context,duplicate)
        return {'FINISHED'}


class IR_OT_project_delete(bpy.types.Operator):
    bl_idname='image_reconstruction.project_delete'
    bl_label='Delete Project'
    bl_description='Delete the active project scene and its reconstruction settings; other scenes and source image files are kept'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,context):return is_active(context.scene)
    def invoke(self,context,event):
        return context.window_manager.invoke_confirm(self,event,title='Delete '+context.scene.name+'?',message='Remove this project scene and its reconstruction settings? Source image files are kept.',confirm_text='Delete Project',icon='ERROR')
    def execute(self,context):
        from .addon import _jobs
        if any(job['thread'].is_alive() for job in _jobs):
            self.report({'ERROR'},_ir_iface('Wait for the current solve to finish before deleting a project.'));return {'CANCELLED'}
        doomed=context.scene
        # Switch to a neutral scene, so deletion never silently activates another
        # reconstruction. User objects elsewhere are not removed or purged.
        replacement=next((s for s in bpy.data.scenes if s!=doomed and not is_project(s)),None)
        if replacement is None:replacement=bpy.data.scenes.new('Scene')
        context.window.scene=replacement
        bpy.data.scenes.remove(doomed)
        refresh_images(context)
        return {'FINISHED'}

def draw_header(layout,context):
    layout.operator('image_reconstruction.project_new',text='Create New Project',icon='ADD')
    layout.operator('image_construction.project_import',icon='IMPORT')
    row=layout.row(align=True)
    left=row.row(align=True);left.ui_units_x=1;left.enabled=bool(projects())
    left.menu('IR_MT_project_select',text='',icon='DOWNARROW_HLT')
    middle=row.row(align=True);middle.alignment='CENTER'
    middle.label(text=context.scene.name if is_active(context.scene) else 'No Active Project')
    if is_active(context.scene):
        # Keep the editor synchronized after Blender restores editor state on scene changes.
        # RNA changes must happen outside panel drawing.
        scene=context.scene;area=context.area
        s=scene.image_reconstruction
        expected=scene.image_construction_match.image if mode(scene)=='PERSPECTIVE' else (s.images[min(s.image_index,len(s.images)-1)].image if s.images else None)
        if area.type=='IMAGE_EDITOR' and area.spaces.active.image!=expected and area.as_pointer() not in _pending:
            pointer=area.as_pointer();window=context.window
            _pending.add(pointer)
            def show():
                _pending.discard(pointer)
                try:
                    if window.scene==scene and is_active(scene) and area.type=='IMAGE_EDITOR':
                        picked=area.spaces.active.image
                        index=next((i for i,e in enumerate(s.images) if e.image==picked),None) if picked else None
                        if mode(scene)=='RECONSTRUCTION' and index is not None:
                            with bpy.context.temp_override(window=window,area=area):s.image_index=index
                        else:
                            area.spaces.active.image=scene.image_construction_match.image if mode(scene)=='PERSPECTIVE' else (s.images[min(s.image_index,len(s.images)-1)].image if s.images else None)
                        area.tag_redraw()
                except (ReferenceError,AttributeError,IndexError):pass
            bpy.app.timers.register(show)
        layout.prop(context.scene,'name',text='Project Name')
        return True
    return False

def draw_delete(layout):
    layout.separator()
    layout.operator('image_construction.project_export_options',icon='EXPORT')
    layout.operator('image_reconstruction.project_duplicate',text='Duplicate Project',icon='DUPLICATE')
    row=layout.row();row.alert=True
    row.operator('image_reconstruction.project_delete',text='Delete Project',icon='TRASH')

CLASSES=(IR_OT_project_new,IR_OT_project_close,IR_OT_project_select,IR_MT_project_select,IR_OT_project_duplicate,IR_OT_project_delete)
def register():
    from . import project_cleanup
    project_cleanup.register()
    from . import project_transfer
    project_transfer.register()
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.Scene.ir_project_choice=EnumProperty(name='Project',items=choices,get=choice_get,set=choice_set)
def unregister():
    global _signature
    from . import project_cleanup
    project_cleanup.unregister()
    from . import project_transfer
    project_transfer.unregister()
    del bpy.types.Scene.ir_project_choice
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
    _item_history.clear();_signature=None
    _pending.clear()
