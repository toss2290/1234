"""One-point horizon projected from the selected Up Axis, linked to Roll."""
import math
from mathutils import Vector,Matrix


def geometry(s):
    if s.vanishing_mode!='1' or not s.image:return None
    from . import perspective as pm
    try:r=pm.solve(pm.orientation_payload(s))
    except ValueError:return None
    rotation=Matrix(r['world_to_camera']);normal=rotation.col['XYZ'.index(s.axis_b)]
    f=r['focal_px'];cx,cy=r['principal'];w,h=r['width'],r['height']
    # Horizon is n.K^-1.p=0, in image pixels with Y upwards.
    a=normal.x/f;b=-normal.y/f;c=normal.z-normal.x*cx/f+normal.y*(h-cy)/f
    length=math.hypot(a,b)
    if length<1e-10:return None
    a/=length;b/=length;c/=length
    center=Vector((w/2,h/2));center-=Vector((a,b))*(a*center.x+b*center.y+c)
    direction=Vector((b,-a))
    if direction.x<0:direction=-direction
    ends=[center+direction*t*w for t in (-.3,.3)]
    return r,[(p.x/w,p.y/h) for p in ends]


def handles(s):
    g=geometry(s)
    return [('H1',g[1][0]),('H2',g[1][1])] if g else []


def move(s,uv):
    g=geometry(s)
    if not g:return
    r,_=g;rotation=Matrix(r['world_to_camera']);axis=rotation.col['XYZ'.index(s.axis_a)].normalized()
    up=Vector((0,-1,0));base=(up-axis*up.dot(axis)).normalized();tangent=axis.cross(base)
    ray=Vector(((uv[0]*r['width']-r['principal'][0])/r['focal_px'],((1-uv[1])*r['height']-r['principal'][1])/r['focal_px'],1))
    normal=axis.cross(ray)
    if normal.length<1e-8:return
    normal.normalize();angle=math.atan2(normal.dot(tangent),normal.dot(base))
    # A line has no preferred normal sign; keep the nearest roll branch.
    angle+=round((s.roll-angle)/math.pi)*math.pi
    s.roll=angle


def draw(s,canvas,region):
    g=geometry(s)
    if not g:return
    from . import perspective as pm
    from .addon import contrast_lines
    import gpu
    ends=[canvas.view_to_region(*p,clip=False) for p in g[1]]
    segment=pm.clipped_guide(ends[0],ends[1],(0,0,region.width,region.height))
    if segment:
        from . import guide_appearance as appearance
        appearance.line(gpu.shader.from_builtin('UNIFORM_COLOR'),segment[0],segment[1],(1,.7,.12,.8),s)
