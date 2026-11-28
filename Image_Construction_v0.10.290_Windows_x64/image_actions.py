"""Image entry edits; source image files are never modified."""
from .i18n import iface as _ir_iface
import bpy,json,uuid
from pathlib import Path


IMAGE_EXTENSIONS={'.jpg','.jpeg','.png','.tif','.tiff','.bmp','.tga','.exr','.hdr','.webp','.jp2','.j2c','.cin','.dpx','.sgi','.rgb','.rgba','.bw','.iris','.psd','.dds'}

def image_extension(item):
    for value in (item.path,item.get('name','')):
        extension=Path(value).suffix
        if extension.lower() in IMAGE_EXTENSIONS:return extension
    return ''

def editable_image_name(item):
    name=item.get('name','');extension=image_extension(item)
    return name[:-len(extension)] if extension and name.lower().endswith(extension.lower()) else name


def rename(item,value,kind):
    from .addon import current_solution,digest,project
    from .orientation import calibration_fingerprint,geometry_fingerprint
    old=item.get('name','');value=value.strip()
    if not value or value==old:return
    s=item.id_data.image_reconstruction
    taken={p.name for p in getattr(s,kind) if p.as_pointer()!=item.as_pointer()}
    extension=image_extension(item) if kind=='images' else ''
    if kind=='images' and not extension and Path(value).suffix.lower() in IMAGE_EXTENSIONS:
        extension=Path(value).suffix
    if extension:
        supplied=Path(value).suffix
        if supplied.lower() in IMAGE_EXTENSIONS:value=value[:-len(supplied)]
        if not value.strip():return
    base=value;value=base+extension;number=1
    while value in taken:
        value=f'{base}.{number:03d}{extension}';number+=1
    result=current_solution(s)
    item['name']=value
    if kind=='points' and old:
        for prop in ('scale_a','scale_b','axis_a','axis_b','axis_line_a','axis_line_b','axis_line_c','axis_line_d','axis_x','axis_plane','floor_a','floor_b','floor_c','floor_d','floor_anchor','origin','origin_2','origin_3','origin_4'):
            if getattr(s,prop)==old:setattr(s,prop,value)
    if result:
        result['fingerprint']=digest(s)
        if 'calibration_fingerprint' in result:result['calibration_fingerprint']=calibration_fingerprint(project(s))
        if 'geometry_fingerprint' in result:result['geometry_fingerprint']=geometry_fingerprint(project(s))
        s.solution=json.dumps(result,allow_nan=False)


def ready(c):
    from .addon import _jobs
    if not c.scene:return False
    s=c.scene.image_reconstruction
    return 0<=s.image_index<len(s.images) and not any(j['thread'].is_alive() for j in _jobs)


class IR_OT_duplicate_image(bpy.types.Operator):
    bl_idname='image_reconstruction.duplicate_image'
    bl_label='Duplicate Selected Image'
    bl_description='Duplicate the selected image entry, lens settings and marks. Source files are not copied or changed; the duplicate is not an additional viewpoint'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c):return ready(c)
    def execute(self,c):
        s=c.scene.image_reconstruction;index=s.image_index;source=s.images[index]
        values={key:getattr(source,key) for key in ('name','path','image','width','height','lens_mode','lens','lens_source','enabled','horizontal_flipped','source_image','source_width','source_height','lens_canvas_factor')}
        marks=[(o.point_id,o.x,o.y,o.enabled) for o in s.observations if o.image_id==source.uid]
        entry=s.images.add();entry.uid=uuid.uuid4().hex
        for key,value in values.items():setattr(entry,key,value)
        uid=entry.uid
        for pid,x,y,enabled in marks:
            mark=s.observations.add();mark.image_id=uid;mark.point_id=pid;mark.x=x;mark.y=y;mark.enabled=enabled
        s.images.move(len(s.images)-1,index+1);s.image_index=index+1
        s.status='Image duplicated. Solve again after editing the image set.'
        if c.area:c.area.tag_redraw()
        return {'FINISHED'}


class IR_OT_flip_image(bpy.types.Operator):
    bl_idname='image_reconstruction.flip_image'
    bl_label='Flip Selected Image Horizontally'
    bl_description='Mirror this image in a packed project copy and clear its marker placements. Markers on other images and source files stay unchanged. Place matching markers again before solving'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c):
        return ready(c) and c.scene.image_reconstruction.images[c.scene.image_reconstruction.image_index].image is not None
    def execute(self,c):
        import numpy as np
        from .addon import show_selected
        s=c.scene.image_reconstruction;entry=s.images[s.image_index];source=entry.image
        width,height=source.size
        if width<=0 or height<=0 or source.channels!=4:
            self.report({'ERROR'},_ir_iface('Load a supported RGBA image before flipping.'));return {'CANCELLED'}
        flipped=None
        try:
            pixels=np.empty(width*height*4,dtype=np.float32);source.pixels.foreach_get(pixels)
            pixels=pixels.reshape(height,width,4)[:,::-1,:].copy().reshape(-1)
            flipped=bpy.data.images.new(entry.name+' (Flipped)',width=width,height=height,alpha=True,float_buffer=source.is_float)
            flipped.colorspace_settings.name=source.colorspace_settings.name
            flipped.alpha_mode=source.alpha_mode
            flipped.pixels.foreach_set(pixels);flipped.update();flipped.pack()
        except Exception as exc:
            if flipped:bpy.data.images.remove(flipped)
            self.report({'ERROR'},_ir_iface(str(exc)));return {'CANCELLED'}
        source.use_fake_user=True
        entry.image=flipped;entry.width=width;entry.height=height
        entry.horizontal_flipped=not entry.horizontal_flipped
        for index in range(len(s.observations)-1,-1,-1):
            if s.observations[index].image_id==entry.uid:s.observations.remove(index)
        if s.floor_guide_image==entry.uid:
            guides=list(s.floor_guide_points)
            for i in range(0,16,2):guides[i]=1-guides[i]
            s.floor_guide_points=guides
        s.status='Image flipped horizontally; its marker placements were cleared. Place matching markers again before solving.'
        show_selected(s,c)
        if c.area:c.area.tag_redraw()
        return {'FINISHED'}


CLASSES=(IR_OT_duplicate_image,IR_OT_flip_image)
def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
def unregister():
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
