"""Visual-only projections of reconstructed features without image observations."""
import math
import numpy as np


def projections(result,image_id,placed,enabled):
    camera=result.get('cameras',{}).get(image_id)
    if not camera:return []
    rotation=np.asarray(camera['world_to_camera']);center=np.asarray(camera['center'])
    w,h=camera['width'],camera['height'];cx,cy=(w-1)/2,(h-1)/2
    output=[]
    for uid,point in result['points'].items():
        if uid in placed or uid not in enabled:continue
        q=rotation@(np.asarray(point)-center)
        if not np.isfinite(q).all() or q[2]<=1e-6:continue
        x,y=q[:2]/q[2]*camera['focal_px']+[cx,cy]
        if not math.isfinite(x) or not math.isfinite(y):continue
        outside=not (0<=x<=w-1 and 0<=y<=h-1)
        direction=(0.,0.)
        if outside:
            dx,dy=x-cx,y-cy
            scale=min(cx/abs(dx) if dx else float('inf'),cy/abs(dy) if dy else float('inf'))
            x,y=cx+scale*dx,cy+scale*dy
            length=math.hypot(dx,dy);direction=(dx/length,dy/length)
        output.append((uid,float(x),float(y),outside,direction))
    return output


def screen_markers(context,s,image,result):
    if not s.show_overlays or not s.show_off_cam or not result:return []
    points={p.uid for p in s.points if p.enabled}
    placed={o.point_id for o in s.observations if o.image_id==image.uid}
    output=[]
    for uid,x,y,outside,direction in projections(result,image.uid,placed,points):
        sx,sy=context.region.view2d.view_to_region((x+.5)/image.width,1-(y+.5)/image.height,clip=False)
        dx,dy=direction[0],-direction[1]
        if outside:sx-=dx*9;sy-=dy*9
        output.append((uid,sx,sy,outside,dx,dy))
    return output


def draw(context,s,image,result,shader):
    if not s.show_off_cam or not result:return
    from .quality import diagnostics,COLORS
    from gpu_extras.batch import batch_for_shader
    import blf
    points={p.uid:p for p in s.points if p.enabled}
    # Even disabled observations are still placed marks; never draw over them.
    placed={o.point_id for o in s.observations if o.image_id==image.uid}
    grades=diagnostics(s)['points'];view=context.region.view2d
    for uid,sx,sy,outside,dx,dy in screen_markers(context,s,image,result):
        ring=[(sx+5*math.cos(j*math.tau/20),sy+5*math.sin(j*math.tau/20)) for j in range(21)]
        lines=[v for a,b in zip(ring,ring[1:]) for v in (a,b)]
        if outside:
            tip=(sx+dx*9,sy+dy*9)
            lines.extend([tip,(sx+dx*5-dy*3,sy+dy*5+dx*3),tip,(sx+dx*5+dy*3,sy+dy*5-dx*3)])
        grade=grades.get(uid,('UNKNOWN',None))[0]
        color=(*COLORS[grade][:3],.15)
        shader.bind();shader.uniform_float('color',color)
        batch_for_shader(shader,'LINES',{'pos':lines}).draw(shader)
        blf.size(0,11);blf.color(0,*color);blf.position(0,sx+8,sy+8,0);blf.draw(0,points[uid].name)
