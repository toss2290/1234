"""Portable scene-backed project files, appended without replacing the current file."""
from .i18n import iface as _ir_iface
import json
import os
import uuid
import hashlib
import tempfile
from zipfile import ZipFile,ZIP_DEFLATED,BadZipFile
from pathlib import Path
import bpy
from bpy.props import StringProperty,EnumProperty
from bpy_extras.io_utils import ExportHelper,ImportHelper


def dependencies(scene):
    users=bpy.data.user_map()
    found={scene}
    while True:
        more={data for data,owners in users.items() if owners & found}
        if more <= found:return found
        found.update(more)


EXPORT_CONTENTS=[('SETUP','Project Setup Only','Images, calibration settings, markers, cameras and guide mesh'),('ALL','Entire Project Scene','Include all scene objects, materials, modifiers and animation')]
MAGIC=b'ICPROJECT\x00\x01\x00'


def digest(path):
    result=hashlib.sha256()
    with open(path,'rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):result.update(chunk)
    return result.hexdigest()


def setup_copy(scene):
    from .projects import mode
    if mode(scene)=='PERSPECTIVE':
        keep={v.camera for v in scene.ic_match_views if v.camera}
        if scene.image_construction_match.guide_mesh:keep.add(scene.image_construction_match.guide_mesh)
    else:
        from .addon import generated_objects
        keep=set(generated_objects(scene))
    copy=scene.copy()
    copy['ic_export_contents']='SETUP'
    for collection in list(copy.collection.children):copy.collection.children.unlink(collection)
    for obj in list(copy.collection.objects):copy.collection.objects.unlink(obj)
    collection=bpy.data.collections.new('Project Setup')
    copy.collection.children.link(collection)
    for original in scene.collection.children_recursive:
        if original.get('ir_session')==scene.image_reconstruction.session_id:
            for key in original.keys():collection[key]=original[key]
    for obj in keep:
        if obj in scene.objects[:]:collection.objects.link(obj)
    if copy.camera not in keep:copy.camera=None
    for marker in list(copy.timeline_markers):
        if marker.camera not in keep:copy.timeline_markers.remove(marker)
    copy.world=None
    if hasattr(copy,'compositing_node_group'):copy.compositing_node_group=None
    if hasattr(copy,'use_nodes'):copy.use_nodes=False
    return copy,collection


def export_project(scene,filepath,contents='ALL'):
    from .projects import is_project,mode
    if not is_project(scene):raise ValueError('Select a project to export.')
    path=Path(filepath).resolve()
    if bpy.data.filepath and path==Path(bpy.data.filepath).resolve():
        raise ValueError('Choose a separate file; do not overwrite the open blend file.')
    if mode(scene)=='PERSPECTIVE':
        from .perspective import save_view
        save_view(scene)
    if contents=='SETUP':
        copy,collection=setup_copy(scene)
        try:return export_project(copy,filepath,'ALL')
        finally:
            bpy.data.scenes.remove(copy)
            bpy.data.collections.remove(collection)
    data=dependencies(scene)
    for entry in scene.image_reconstruction.images:
        if entry.image:data.add(entry.image)
    for entry in scene.ic_match_views:
        for image in (entry.image,entry.source_image):
            if image:data.add(image)
    if scene.image_construction_match.image:data.add(scene.image_construction_match.image)
    images=[item for item in data if isinstance(item,bpy.types.Image)]
    for image in images:
        if image.source not in {'FILE','GENERATED','TILED'}:
            raise ValueError('Project export supports still images. Unsupported image: '+image.name)
        if not image.packed_file:
            try:image.pack()
            except RuntimeError as exc:raise ValueError('Could not pack image '+image.name+': '+str(exc)) from exc
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with tempfile.TemporaryDirectory(prefix='icp_export_') as folder:
            payload=Path(folder)/'project.blend'
            bpy.data.libraries.write(str(payload),{scene,*images},path_remap='ABSOLUTE',fake_user=True,compress=False)
            manifest=dict(format='Image Construction Project',version=1,contents=scene.get('ic_export_contents',contents),sha256=digest(payload),size=payload.stat().st_size)
            temporary.write_bytes(MAGIC)
            with ZipFile(temporary,'a',compression=ZIP_DEFLATED) as archive:
                archive.writestr('manifest.json',json.dumps(manifest))
                archive.write(payload,'project.blend')
        os.replace(temporary,path)
    finally:
        if temporary.exists():temporary.unlink()


def import_projects(filepath):
    with open(filepath,'rb') as stream:header=stream.read(len(MAGIC))
    if header!=MAGIC:
        if Path(filepath).suffix.lower()=='.blend':return append_projects(filepath)
        raise ValueError('This is not a supported Image Construction project file.')
    try:
        with ZipFile(filepath) as archive,tempfile.TemporaryDirectory(prefix='icp_import_') as folder:
            if archive.namelist().count('manifest.json')!=1 or archive.namelist().count('project.blend')!=1:
                raise ValueError('The project file is incomplete.')
            if archive.getinfo('manifest.json').file_size>65536:raise ValueError('Invalid project header.')
            manifest=json.loads(archive.read('manifest.json'))
            if manifest.get('format')!='Image Construction Project' or manifest.get('version')!=1:
                raise ValueError('Unsupported project format version. Update Image Construction.')
            if archive.getinfo('project.blend').file_size!=manifest.get('size'):
                raise ValueError('The project data size is invalid.')
            payload=Path(folder)/'project.blend'
            with archive.open('project.blend') as source,payload.open('wb') as target:
                for chunk in iter(lambda:source.read(1024*1024),b''):target.write(chunk)
            if digest(payload)!=manifest.get('sha256'):raise ValueError('The project file is damaged (integrity check failed).')
            return append_projects(str(payload))
    except (BadZipFile,KeyError,json.JSONDecodeError) as exc:
        raise ValueError('The project file is damaged or incomplete.') from exc


def append_projects(filepath):
    from .projects import is_project
    with bpy.data.libraries.load(filepath,link=False) as (source,target):
        target.scenes=list(source.scenes)
    imported=[]
    for scene in target.scenes:
        if not is_project(scene):
            bpy.data.scenes.remove(scene);continue
        scene['ir_project_closed']=False;scene.use_fake_user=True
        old=scene.image_reconstruction.session_id;new=uuid.uuid4().hex
        scene.image_reconstruction.session_id=new
        for item in [*scene.objects,*scene.collection.children_recursive]:
            if old and item.get('ir_session')==old:item['ir_session']=new
        # Pointer remapping is handled by Blender; repair cached camera names.
        records=json.loads(scene.get('ic_match_timeline','[]'))
        for record in records:
            marker=scene.timeline_markers.get(record['name'])
            if marker and marker.camera:record['camera']=marker.camera.name
        if records:scene['ic_match_timeline']=json.dumps(records)
        for layer in scene.view_layers:layer.update()
        imported.append(scene)
    if not imported:raise ValueError('No Image Construction projects found in this file.')
    return imported


def idle():
    from .addon import _jobs
    return not any(job['thread'].is_alive() for job in _jobs)


class IC_OT_project_export_options(bpy.types.Operator):
    bl_idname='image_construction.project_export_options'
    bl_label='Export Project'
    contents:EnumProperty(name='Include',items=EXPORT_CONTENTS,default='ALL')
    @classmethod
    def poll(cls,c):return IC_OT_project_export.poll(c)
    def invoke(self,c,event):return c.window_manager.invoke_props_dialog(self,width=480,confirm_text='Choose File')
    def draw(self,c):
        self.layout.prop(self,'contents',expand=True)
        self.layout.separator()
        self.layout.label(text='Both options include images and project settings.')
        if self.contents=='SETUP':self.layout.label(text='Includes generated cameras, markers and guide mesh.')
        else:self.layout.label(text='Also includes objects you added or modeled.')
    def execute(self,c):
        bpy.ops.image_construction.project_export('INVOKE_DEFAULT',contents=self.contents)
        return {'FINISHED'}


class IC_OT_project_export(bpy.types.Operator,ExportHelper):
    bl_idname='image_construction.project_export'
    bl_label='Export Project'
    bl_description='Export an Image Construction project with packed images'
    filename_ext='.icp'
    filter_glob:StringProperty(default='*.icp',options={'HIDDEN'})
    contents:EnumProperty(name='Include',items=EXPORT_CONTENTS,default='ALL')
    @classmethod
    def poll(cls,c):
        from .projects import is_active
        return is_active(c.scene) and idle()
    def invoke(self,c,event):
        self.filepath=bpy.path.clean_name(c.scene.name)+'.icp'
        return ExportHelper.invoke(self,c,event)
    def execute(self,c):
        try:export_project(c.scene,self.filepath,self.contents)
        except Exception as exc:self.report({'ERROR'},_ir_iface(str(exc)));return {'CANCELLED'}
        self.report({'INFO'},_ir_iface('Project exported with packed images.'));return {'FINISHED'}


class IC_OT_project_import(bpy.types.Operator,ImportHelper):
    bl_idname='image_construction.project_import'
    bl_label='Import Project'
    bl_description='Import an Image Construction project as a separate scene'
    bl_options={'REGISTER','UNDO'}
    filename_ext='.icp'
    filter_glob:StringProperty(default='*.icp;*.blend',options={'HIDDEN'})
    @classmethod
    def poll(cls,c):return bool(c.window) and idle()
    def execute(self,c):
        from .projects import activate
        try:scenes=import_projects(self.filepath)
        except Exception as exc:self.report({'ERROR'},_ir_iface(str(exc)));return {'CANCELLED'}
        activate(c,scenes[0])
        self.report({'INFO'},_ir_iface(f'Imported {len(scenes)} project(s).'));return {'FINISHED'}


CLASSES=(IC_OT_project_export,IC_OT_project_import,IC_OT_project_export_options)
def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
def unregister():
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
