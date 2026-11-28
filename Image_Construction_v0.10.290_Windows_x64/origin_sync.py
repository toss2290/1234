"""World-origin overlays without rebasing the stored calibration or moving geometry."""
from mathutils import Vector, Matrix
from bpy.app.handlers import persistent


def manual_offset(s):
    camera=s.camera
    if not camera or camera not in s.id_data.objects[:]:return Vector()
    base=camera.get('ic_match_base_center')
    return camera.matrix_world.translation-Vector(base) if base is not None else Vector()


def shift_baseline(obj,delta):
    if obj.get('ic_match_base_center') is not None:
        obj['ic_match_base_center']=list(Vector(obj['ic_match_base_center'])+delta)


def offset(s):
    from . import perspective as pm
    return Vector(s.project_translation)+pm.floor_height_vector(s)+manual_offset(s)


def display_result(s):
    from . import perspective as pm
    r=pm.result(s)
    if not r:return None
    r=dict(r);r['center']=list(Vector(r['center'])+offset(s))
    return r


def reference_vector(s):
    v=Vector();v['XYZ'.index(s.reference_axis[-1])]=s.reference_length*(-1 if s.reference_axis[0]=='-' else 1)
    return v


def points(s):
    from . import perspective as pm
    r=display_result(s)
    if not r:
        # Keep the original editable handles available while correcting a bad match.
        try:return tuple(s.origin),pm.reference_point(s)
        except ValueError:return tuple(s.origin),None
    return pm.project(r,(0,0,0)),pm.project(r,reference_vector(s))


def store_center(s,r,center):
    from . import perspective as pm
    raw=dict(r);raw['center']=list(center)
    origin=pm.project(raw,(0,0,0));end=pm.project(raw,reference_vector(s))
    if origin is None or end is None:raise ValueError('Origin and reference must remain in front of the camera.')
    data=pm.orientation_payload(s);data['origin']=origin
    data['reference']=dict(end=end,axis='XYZ'.index(s.reference_axis[-1]),sign=-1 if s.reference_axis[0]=='-' else 1,length=s.reference_length)
    pm.solve(data)
    delta=Vector(((end[0]-origin[0])*r['width'],(end[1]-origin[1])*r['height']))
    pm._changing.add(s.as_pointer())
    try:
        s.origin=origin;s.reference_end=end;s.reference_span=delta.length/r['width']
    finally:pm._changing.discard(s.as_pointer())
    pm.changed(s,None)


def move_origin(s,uv):
    from . import perspective as pm
    r=display_result(s)
    if not r or offset(s).length_squared<1e-14:
        s.origin=uv;return
    depth=-(Matrix(r['world_to_camera'])@Vector(r['center'])).z
    if depth<=.001:raise ValueError('World origin is behind the camera.')
    position=pm.point_at_depth(r,uv,depth)
    store_center(s,r,Vector(r['center'])-position-offset(s))


def move_reference(s,uv):
    from . import perspective as pm
    r=display_result(s)
    if not r or offset(s).length_squared<1e-14:
        pm.move_reference(s,uv);return
    origin,end=points(s)
    if origin is None or end is None:raise ValueError('World reference is behind the camera.')
    direction=Vector(((end[0]-origin[0])*r['width'],(end[1]-origin[1])*r['height']))
    if direction.length<1e-7:raise ValueError('Reference axis points into the camera.')
    direction.normalize()
    delta=Vector(((uv[0]-origin[0])*r['width'],(uv[1]-origin[1])*r['height']))
    length=max(13,delta.dot(direction))
    end=(origin[0]+direction.x*length/r['width'],origin[1]+direction.y*length/r['height'])
    data=pm.orientation_payload(s);data['origin']=origin
    data['reference']=dict(end=end,axis='XYZ'.index(s.reference_axis[-1]),sign=-1 if s.reference_axis[0]=='-' else 1,length=s.reference_length)
    matched=pm.solve(data)
    store_center(s,matched,Vector(matched['center'])-offset(s))


@persistent
def transformed(scene,depsgraph):
    if any(getattr(u.id,'type',None)=='CAMERA' and u.is_updated_transform for u in depsgraph.updates):
        from .live_guides import redraw
        redraw()
