"""Synchronize existing P.Match setup; explicitly create only missing objects."""
from .i18n import iface as _ir_iface
import bpy,json,hashlib
_busy=set()


def camera_ok(scene,obj):
    return bool(obj and obj in scene.objects[:] and obj.type=='CAMERA' and obj.get('ic_perspective_camera') and len(obj.users_scene)==1)


def guide_ok(s):
    obj=s.guide_mesh
    return bool(obj and obj in s.id_data.objects[:] and obj.type=='MESH' and obj.get('ic_perspective_guide') and len(obj.users_scene)==1)


def action_label(scene):
    # Derive the label from surviving setup objects, including a retained guide.
    exists=any((obj.type=='CAMERA' and obj.get('ic_perspective_camera')) or
               (obj.type=='MESH' and obj.get('ic_perspective_guide')) for obj in scene.objects)
    return 'Update Setup' if exists else 'Create Setup'


def missing(scene):
    s=scene.image_construction_match
    if scene.ic_match_views:
        if any(v.image and not camera_ok(scene,s.camera if i==scene.ic_match_loaded else v.camera) for i,v in enumerate(scene.ic_match_views)):return True
    elif s.image and not camera_ok(scene,s.camera):return True
    return bool(s.image and s.import_guide_mesh and s.preview!='OFF')


def mesh_signature(obj):
    return hashlib.sha256(repr(([tuple(v.co) for v in obj.data.vertices],[tuple(e.vertices) for e in obj.data.edges],[tuple(p.vertices) for p in obj.data.polygons])).encode()).hexdigest()


def pristine(guide):
    if guide.mode!='OBJECT' or guide.modifiers:return False
    baseline=guide.get('ic_guide_mesh_baseline')
    if baseline is not None:return baseline==mesh_signature(guide)
    # Older releases saved guide dimensions but not a geometry checksum.
    # Verify against those dimensions before allowing an automatic replacement.
    from . import perspective as pm
    from types import SimpleNamespace
    try:
        values=json.loads(guide['ic_guide_signature'])
        old=SimpleNamespace(preview_unit=values[0],preview=values[1],viewer_plane=values[2],preview_size=values[4],preview_length=values[5],preview_width=values[6],preview_height=values[7],preview_offset=values[8],extend_from_origin=values[9],guide_negative=values[10])
        floor=pm.guide_floor_center(old)
        def key(p):return tuple(round(float(x),5) for x in p)
        expected=[frozenset(key(p-floor) for p in points) for points,_ in pm.viewer_faces(old,{})]
        actual=[frozenset(key(guide.data.vertices[i].co) for i in poly.vertices) for poly in guide.data.polygons]
        vertices=set().union(*expected)
        return (len(guide.data.vertices)==len(vertices) and set(key(v.co) for v in guide.data.vertices)==vertices and sorted(map(sorted,actual))==sorted(map(sorted,expected)))
    except (KeyError,ValueError,IndexError,TypeError):return False


def can_center(s):
    return guide_ok(s) and pristine(s.guide_mesh)


def draw_translation(layout,s,show_title=True):
    if show_title:layout.label(text='Origin Position')
    normal=next(axis for axis in 'XYZ' if axis not in s.viewer_plane)
    row=layout.row(align=True)
    row.prop(s,'project_offset_x',text=_ir_iface(s.viewer_plane[0]))
    row.prop(s,'project_offset_y',text=_ir_iface(s.viewer_plane[1]))
    layout.prop(s,'floor_height_offset',text=_ir_iface(f'{normal} (Floor Height)'))


def snapshot(s):
    from . import perspective as pm
    return {k:(list(getattr(s,k)) if isinstance(getattr(s,k),bpy.types.bpy_prop_array) else getattr(s,k)) for k in pm.VIEW_FIELDS}


def sync(s):
    from . import perspective as pm,live_guides as live
    scene=s.id_data;key=scene.as_pointer()
    if key in _busy or scene.get('_ic_building_cameras'):return
    _busy.add(key)
    for layer in scene.view_layers:layer.update()
    pointer=s.as_pointer();guarded=pointer in pm._changing;pm._changing.add(pointer)
    try:
        pm.update_floor_height(s,None)
        if camera_ok(scene,s.camera) and pm.result(s):
            live.apply_camera(s,pm.result(s),force=True)
            backgrounds=s.camera.data.background_images
            if backgrounds:backgrounds[0].image=s.image
        pm.save_view(scene)
        state=snapshot(s);image=s.image;camera=s.camera
        try:
            for i,v in enumerate(scene.ic_match_views):
                if i==scene.ic_match_loaded or not v.image or not camera_ok(scene,v.camera):continue
                for k,value in json.loads(v.state).items():
                    if k in pm.VIEW_FIELDS:setattr(s,k,value)
                s.image=v.image;s.camera=v.camera
                try:
                    r=pm.result(s) or pm.match(s)
                    if v.camera.get('ic_match_fingerprint')!=r['fingerprint']:live.apply_camera(s,r,force=True)
                except ValueError as exc:s.status=str(exc)
                v.state=json.dumps(snapshot(s))
        finally:
            for k,value in state.items():setattr(s,k,value)
            s.image=image;s.camera=camera
        if not s.import_guide_mesh and s.preview!='OFF' and guide_ok(s) and pm.result(s):
            guide=s.guide_mesh
            if guide.get('ic_guide_signature')!=pm.guide_export_signature(s):
                # Never replace geometry that the user has started modelling.
                if guide.mode=='OBJECT' and pristine(guide):
                    pm.create_guide_mesh(scene,pm.result(s))
                    if s.center_project_on_create:pm.center_project(scene)
        pm.save_view(scene)
    finally:
        if not guarded:pm._changing.discard(pointer)
        _busy.discard(key)


def centered_changed(s,context):
    from . import perspective as pm
    if s.as_pointer() in pm._changing or s.id_data.as_pointer() in _busy or s.id_data.get('_ic_building_cameras'):return
    if not can_center(s):return
    key=s.id_data.as_pointer();_busy.add(key)
    try:
        if s.center_project_on_create:pm.center_project(s.id_data)
        else:pm.restore_project_placement(s.id_data)
    except ValueError as exc:s.status=str(exc)
    finally:_busy.discard(key)


def create_missing(scene,context):
    from . import perspective as pm
    pm.ensure_views(scene);pm.save_view(scene)
    if not scene.ic_match_views:raise ValueError('Add an image first.')
    s=scene.image_construction_match;original=scene.ic_match_index
    had_camera=any(camera_ok(scene,v.camera) for v in scene.ic_match_views)
    created=0;skipped=[];scene['_ic_building_cameras']=True
    try:
        for i,v in enumerate(scene.ic_match_views):
            if camera_ok(scene,v.camera):continue
            scene.ic_match_index=i;pm.select_view(scene,context)
            try:pm.match(s);pm.create_camera(scene,create_mesh=False);created+=1
            except ValueError as exc:skipped.append((v.name,str(exc)))
            pm.save_view(scene)
        if s.import_guide_mesh and s.preview!='OFF':
            for i,v in enumerate(scene.ic_match_views):
                if not camera_ok(scene,v.camera):continue
                scene.ic_match_index=i;pm.select_view(scene,context)
                try:pm.create_guide_mesh(scene,pm.match(s),new_mesh=True);break
                except ValueError:continue
            if not had_camera and can_center(s) and s.center_project_on_create:pm.center_project(scene)
    finally:
        del scene['_ic_building_cameras']
        scene.ic_match_index=original;pm.select_view(scene,context)
    cameras=[v.camera for v in scene.ic_match_views if camera_ok(scene,v.camera)]
    pm.setup_camera_timeline(scene,cameras)
    s.status=f'Created {created} missing camera'+('s.' if created!=1 else '.')
    if skipped:s.status+=' Check the guidelines and O/R reference in the unmatched images.'
    elif not missing(scene):s.status='Setup complete. Changes update automatically.'
    pm.save_view(scene)
    return cameras,skipped

