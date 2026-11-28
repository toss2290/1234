"""Restore missing source paths without changing project geometry or canvas pixels."""
from .i18n import iface as _ir_iface
import json
from pathlib import Path
import bpy
from bpy.props import StringProperty


def source_filename(path):
    # Blender's // prefix is relative, not a Windows UNC server/share.
    # Extract the filename before pathlib can interpret it as a UNC root.
    return str(path).replace('\\','/').rsplit('/',1)[-1]


def packed_available(image):
    # The working image may be either a packed original or a packed fitted/flipped
    # canvas. Its old external source path is not required to use this project.
    return bool(image and (image.packed_file or len(image.packed_files))
                and image.size[0]>0 and image.size[1]>0)


def missing(s):
    return [i for i in s.images if not packed_available(i.image)
            and i.path and not Path(bpy.path.abspath(i.path)).is_file()]


def candidates(folder,entries):
    from .image_actions import IMAGE_EXTENSIONS
    wanted={source_filename(e.path).casefold() for e in entries}
    found={name:[] for name in wanted}
    for path in Path(folder).rglob('*'):
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS and path.name.casefold() in found:
            found[path.name.casefold()].append(path)
    return found


def restore(s,folder):
    from .addon import digest,project
    from .orientation import calibration_fingerprint,geometry_fingerprint
    entries=missing(s);found=candidates(folder,entries)
    result=json.loads(s.solution) if s.solution else None
    old=project(s)
    valid={key:bool(result and result.get(key)==fn(old)) for key,fn in (
        ('fingerprint',lambda p:digest(s)),('calibration_fingerprint',calibration_fingerprint),('geometry_fingerprint',geometry_fingerprint))}
    restored=[];issues=[];paths={}
    for entry in entries:
        matches=found[source_filename(entry.path).casefold()]
        if len(matches)!=1:
            issues.append(f'{entry.name}: '+('multiple matching filenames; choose a more specific folder.' if matches else 'not found.'))
            continue
        path=matches[0];loaded=None
        try:
            loaded=bpy.data.images.load(str(path),check_existing=False)
            # Reading pixels forces decoding rather than trusting the file header alone.
            if not len(loaded.pixels):raise ValueError('image could not be decoded')
            expected=(entry.source_width or entry.width,entry.source_height or entry.height)
            if tuple(loaded.size)!=expected:raise ValueError(f'dimensions {tuple(loaded.size)} differ from original {expected}')
            source=entry.source_image or entry.image
            # A packed working canvas (including flipped images) is already complete.
            # Only replace an unpacked original, never a transformed working image.
            if source and not source.packed_file:
                source.filepath=str(path);source.reload()
            elif not entry.image:
                if expected!=(entry.width,entry.height) or entry.horizontal_flipped:
                    raise ValueError('working canvas is missing; restore the packed project image before relinking')
                entry.image=loaded;loaded=None
            entry.path=str(path);paths[entry.uid]=bpy.path.abspath(entry.path);restored.append(entry.name)
        except Exception as exc:issues.append(f'{entry.name}: {exc}')
        finally:
            if loaded and loaded.users==0:bpy.data.images.remove(loaded)
    if result and paths:
        payload=project(s,include_orientation=False)
        for key,fn in (('calibration_fingerprint',calibration_fingerprint),('geometry_fingerprint',geometry_fingerprint)):
            if valid[key]:result[key]=fn(payload)
        for image in result.get('calibration_inputs',{}).get('images',[]):
            if image['id'] in paths:image['path']=paths[image['id']]
        s.solution=json.dumps(result,allow_nan=False)
        # Restore projected floor links before recomputing the complete fingerprint.
        if valid['fingerprint']:
            result['fingerprint']=digest(s)
            s.solution=json.dumps(result,allow_nan=False)
    s.relink_report='\n'.join(issues)
    s.status=f'Relinked {len(restored)} image(s); {len(issues)} unresolved.'
    return restored,issues


class IR_OT_relink(bpy.types.Operator):
    bl_idname='image_reconstruction.relink_images'
    bl_label='Relink Missing Images'
    bl_description='Choose the folder containing the original images. Search subfolders; skip ambiguous names and different dimensions. Existing markers and packed canvases are preserved'
    bl_options={'REGISTER','UNDO'}
    directory:StringProperty(subtype='DIR_PATH')

    @classmethod
    def poll(cls,c):
        from .addon import _jobs
        return bool(c.scene and hasattr(c.scene,'image_reconstruction') and missing(c.scene.image_reconstruction) and not any(j['thread'].is_alive() for j in _jobs))

    def invoke(self,c,event):
        c.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self,c):
        from .addon import redraw
        from .projects import refresh_images
        s=c.scene.image_reconstruction
        if not Path(self.directory).is_dir():
            self.report({'ERROR'},_ir_iface('Choose an existing folder.'));return {'CANCELLED'}
        restored,issues=restore(s,self.directory)
        refresh_images(c,c.scene);redraw(c)
        self.report({'WARNING'} if issues else {'INFO'},_ir_iface(s.status))
        return {'FINISHED'}


def draw_recovery(layout,context):
    from .projects import mode
    from .addon import wrapped
    if mode(context.scene)=='PERSPECTIVE':
        from .pm_images import missing_views
        lost=missing_views(context.scene)
        operator='image_construction.match_relink'
        report=context.scene.image_construction_match.relink_report
    else:
        lost=missing(context.scene.image_reconstruction)
        operator='image_reconstruction.relink_images'
        report=context.scene.image_reconstruction.relink_report
    if not lost:return
    width=max(22,int(context.region.width/7.5)-6)
    recovery=layout.box();recovery.alert=True
    recovery.label(text=_ir_iface(f'{len(lost)} missing source image(s)'),icon='ERROR')
    recovery.operator(operator,icon='FILE_FOLDER')
    wrapped(recovery,'Choose the original images. Matching names and dimensions do not verify image contents.',width)
    if report:
        details=layout.box()
        for message in report.splitlines():wrapped(details,message,width)


def register():bpy.utils.register_class(IR_OT_relink)
def unregister():bpy.utils.unregister_class(IR_OT_relink)
