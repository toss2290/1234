"""Preserve a solve for additive marking; never pretend new marks were fitted."""
import json
import numpy as np


def compatible(result, payload):
    baseline=result.get('calibration_inputs')
    if not baseline:return False
    ids={p['id'] for p in baseline['points']}
    subset={k:v for k,v in payload.items() if k!='axes'}
    subset['points']=[p for p in subset['points'] if p['id'] in ids]
    subset['observations']=[o for o in subset['observations'] if o['point_id'] in ids]
    return subset==baseline


def capture(s):
    from .addon import project
    from .orientation import calibration_fingerprint
    if not s.solution:return
    result=json.loads(s.solution)
    payload=project(s,include_orientation=False)
    if result.get('calibration_fingerprint')==calibration_fingerprint(payload):
        payload.pop('axes',None)
        result['calibration_inputs']=payload
        s.solution=json.dumps(result,allow_nan=False)


def retained(s):
    from .addon import project
    from .orientation import calibration_fingerprint
    if not s.solution:return None
    result=json.loads(s.solution)
    payload=project(s,include_orientation=False)
    if (result.get('calibration_fingerprint')==calibration_fingerprint(payload)
            or compatible(result,payload)):
        return result
    return None


def line_segment(source,target,xy):
    """Return the epipolar line clipped to target pixel centres (top-left origin)."""
    from .solver import intrinsic
    r1=np.asarray(source['world_to_camera']);r2=np.asarray(target['world_to_camera'])
    c1=np.asarray(source['center']);c2=np.asarray(target['center'])
    ray=r1.T@np.linalg.solve(intrinsic(source),[xy[0],xy[1],1.])
    normal=np.cross(r2@(c1-c2),r2@ray)
    line=np.linalg.solve(intrinsic(target).T,normal)
    a,b,c=line
    if not np.isfinite(line).all() or np.linalg.norm(line[:2])<1e-12:return None
    w,h=target['width']-1,target['height']-1
    candidates=[]
    if abs(b)>1e-12:candidates.extend([(0,-c/b),(w,-(a*w+c)/b)])
    if abs(a)>1e-12:candidates.extend([(-c/a,0),(-(b*h+c)/a,h)])
    points=[]
    for x,y in candidates:
        if -1e-6<=x<=w+1e-6 and -1e-6<=y<=h+1e-6:
            q=(float(np.clip(x,0,w)),float(np.clip(y,0,h)))
            if not any(np.linalg.norm(np.subtract(q,p))<1e-6 for p in points):points.append(q)
    return points[:2] if len(points)>=2 else None


def draw(context,s,image,result,active,shader):
    if not s.show_epipolar or not result or not active or not active.enabled:return
    target=result['cameras'].get(image.uid)
    if not target:return
    from .addon import contrast_lines
    view=context.region.view2d
    for ob in s.observations:
        if ob.point_id!=active.uid or not ob.enabled or ob.image_id==image.uid:continue
        source=result['cameras'].get(ob.image_id)
        if not source:continue
        segment=line_segment(source,target,(ob.x,ob.y))
        if segment:
            vertices=[view.view_to_region((x+.5)/image.width,1-(y+.5)/image.height,clip=False) for x,y in segment]
            contrast_lines(shader,vertices,(1,.8,.12,.65))
