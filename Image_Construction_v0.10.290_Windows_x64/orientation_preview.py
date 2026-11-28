"""Project the solved world axes and selected floor into each image."""
import math
import blf
import gpu
from mathutils import Matrix,Vector
from gpu_extras.batch import batch_for_shader

def clip_polygon(points,axis,limit,above):
    if not points:return []
    result=[]
    previous=points[-1];previous_inside=(previous[axis]>=limit if above else previous[axis]<=limit)
    for current in points:
        inside=current[axis]>=limit if above else current[axis]<=limit
        if inside!=previous_inside:
            t=(limit-previous[axis])/(current[axis]-previous[axis])
            result.append(previous+(current-previous)*t)
        if inside:result.append(current)
        previous=current;previous_inside=inside
    return result

def project_polygon(points,rotation,center,f,width,height,view):
    camera=[rotation@(Vector(p)-center) for p in points]
    camera=clip_polygon(camera,2,1e-6,True)
    uv=[Vector((.5+f*p.x/p.z/width,.5+f*p.y/p.z/height)) for p in camera]
    for axis,limit,above in [(0,0,True),(0,1,False),(1,0,True),(1,1,False)]:
        uv=clip_polygon(uv,axis,limit,above)
    return [view.view_to_region(p.x,1-p.y,clip=False) for p in uv]

def floor_triangle(points,ids,normal):
    triangle=[Vector(points[uid]) for uid in ids]
    for vertex in triangle:vertex[normal]=0
    return triangle

def inset_label(corner,outline,width,height):
    # Keep the complete text box inside the visible, perspective-projected bounds.
    if len(outline)<3:return None
    poly=[Vector(p) for p in outline]
    center=sum(poly,Vector((0,0)))/len(poly)
    def inside(point):
        crosses=[]
        for a,b in zip(poly,poly[1:]+poly[:1]):
            edge=b-a;delta=point-a
            crosses.append(edge.x*delta.y-edge.y*delta.x)
        return min(crosses)>=-1e-5 or max(crosses)<=1e-5
    for step in range(1,41):
        pos=Vector(corner).lerp(center,step/40)
        dx=width/2+3;dy=height/2+3
        if all(inside(pos+Vector((x,y))) for x,y in ((-dx,-dy),(dx,-dy),(dx,dy),(-dx,dy))):
            return pos.x-width/2,pos.y-height/2
    return None

def rectangle_vertices(settings,result,normal):
    ids=[next((p.uid for p in settings.points if p.name==getattr(settings,'floor_'+key)),None) for key in 'abcd']
    cloud=result.get('points',{})
    if len(set(ids))!=4 or any(uid not in cloud for uid in ids):return []
    vertices=[Vector(cloud[uid]) for uid in ids]
    for vertex in vertices:vertex[normal]=0
    return vertices

def solid_faces(ground,shape,size,height,length=None,width=None,offset=(0,0,0)):
    center=Vector(ground['center']);i,j=ground['planar'];normal=ground['normal']
    center[i]+=offset[i];center[j]+=offset[j]
    radius=ground['radius']*size
    coordinates=([(math.cos(k*math.tau/48)*radius,math.sin(k*math.tau/48)*radius) for k in range(48)]
                 if shape=='CYLINDER' else [(-radius,-radius),(radius,-radius),(radius,radius),(-radius,radius)])
    if shape=='CUBE':
        rx=ground['radius']*(size if length is None else length)
        ry=ground['radius']*(size if width is None else width)
        coordinates=[(-rx,-ry),(rx,-ry),(rx,ry),(-rx,ry)]
    bottom=[]
    for u,v in coordinates:
        p=center.copy();p[i]+=u;p[j]+=v;bottom.append(p)
    top=[p.copy() for p in bottom]
    for p in top:p[normal]+=2*ground['radius']*height
    faces=[(bottom,True),(top,False)]
    for k in range(len(bottom)):
        n=(k+1)%len(bottom);faces.append(([bottom[k],bottom[n],top[n],top[k]],False))
    return faces



AXIS_COLORS={'X':(1,.2,.15,1),'Y':(.25,1,.3,1),'Z':(.3,.55,1,1)}

def axis_source_segment(settings,result):
    from .axis_midlines import active,preview_pairs
    if active(settings):return [line.mean(axis=0) for line in preview_pairs(settings,result)]
    if settings.floor_method=='RECTANGLE':
        from .rectangle_floor import preview_heading
        return preview_heading(settings,result)
    ids=[next((p.uid for p in settings.points if p.name==getattr(settings,k)),None) for k in ('axis_a','axis_b')]
    cloud=result.get('points',{})
    if ids[0]==ids[1] or not all(uid in cloud for uid in ids):return []
    return [cloud[uid] for uid in ids]

def axis_segment(settings,result):
    """Use solved geometry, projecting onto the actual floor, not its viewer."""
    if not result.get('orientation_preview') or settings.floor_method=='GUIDES':return []
    segment=[Vector(p) for p in axis_source_segment(settings,result)]
    if not segment:return []
    ground=result.get('ground_preview')
    if ground and ground.get('method')!='NONE':
        # Orientation puts the constrained floor at zero, including floor height.
        # Viewer offsets are visual aids and must not move the heading.
        for p in segment:p[ground['normal']]=0
    if (segment[1]-segment[0]).length<1e-8:return []
    return segment


def axis_projection_connectors(settings,result):
    segment=axis_segment(settings,result)
    if not segment:return []
    pairs=[]
    for start,end in zip(axis_source_segment(settings,result),segment):
        start=Vector(start)
        if (start-end).length>1e-8:pairs.append((start,end))
    return pairs

def dashed_segment(a,b):
    """Screen-space dashes keep the ghost projection readable at any zoom."""
    a,b=Vector(a),Vector(b);delta=b-a;length=delta.length
    if length<2:return []
    direction=delta/length
    points=[]
    # Bound draw work even when the editor is zoomed far into a large image.
    step=max(10.,length/2048)
    for i in range(int(math.ceil(length/step))):
        start=i*step;end=min(start+step*.5,length)
        points.extend((a+direction*start,a+direction*end))
    return points


def draw(context,settings,image,result):
    if not result.get('orientation_preview'):return
    camera=result['cameras'].get(image.uid)
    if not camera:return
    rotation=Matrix(camera['world_to_camera']);center=Vector(camera['center'])
    view=context.region.view2d;f=camera['focal_px']
    def project(point):
        q=rotation@(Vector(point)-center)
        if q.z<=1e-8:return None
        u=(f*q.x/q.z+(image.width-1)/2+.5)/image.width
        v=1-(f*q.y/q.z+(image.height-1)/2+.5)/image.height
        return view.view_to_region(u,v,clip=False)
    shader=gpu.shader.from_builtin('UNIFORM_COLOR')
    def batch(points,color,kind='LINES'):
        # Text drawing can reset blending between overlay batches.
        gpu.state.blend_set('ALPHA')
        shader.bind();shader.uniform_float('color',color)
        batch_for_shader(shader,kind,{'pos':points}).draw(shader)
    ground=result.get('ground_preview')
    if ground and settings.show_ground:
        # Recompute for older saved results too: distant reconstructed points
        # must not inflate this local floor reference.
        from .orientation import ground_patch
        ids=[next((p.uid for p in settings.points if p.name==getattr(settings,k)),None) for k in ('floor_a','floor_b','floor_c')]
        if ground.get('method') not in {'GUIDES','NONE','RECTANGLE'} and all(uid in result['points'] for uid in ids):
            ground=ground_patch(result['points'],ids,ground['normal'])
        # Normalize older saved previews too; the oriented origin is world zero.
        anchor=[0,0,0]
        if ground.get('method')=='NONE':anchor[ground['normal']]=ground['center'][ground['normal']]
        ground=dict(ground,center=anchor)
        c=Vector(ground['center']);radius=ground['radius']*settings.ground_size;i,j=ground['planar']
        c[i]+=settings.ground_viewer_offset[i];c[j]+=settings.ground_viewer_offset[j]
        def location(u,v):
            p=c.copy();p[i]+=u;p[j]+=v;return p
        def polygon(points):return project_polygon(points,rotation,center,f,image.width,image.height,view)
        triangle=settings.ground_shape=='TRIANGLE' and ground.get('method') not in {'GUIDES','NONE'}
        rectangle=settings.ground_shape=='RECTANGLE' and ground.get('method')=='RECTANGLE'
        corners=rectangle_vertices(settings,result,ground['normal']) if rectangle else []
        if settings.ground_shape in {'CUBE','CYLINDER'}:
            faces=solid_faces(ground,settings.ground_shape,settings.ground_size,settings.ground_viewer_height,settings.ground_length,settings.ground_width,settings.ground_viewer_offset)
            # Transparent faces are painted back-to-front in camera space.
            faces.sort(key=lambda face:sum((rotation@(p-center)).z for p in face[0])/len(face[0]),reverse=True)
            for face,contact in faces:
                outline=polygon(face)
                if len(outline)<3:continue
                color=(1,.6,.12) if contact else (.25,.7,1)
                alpha=min(1,settings.ground_opacity*(1.7 if contact else .55))
                batch(outline,(*color,alpha),'TRI_FAN')
                # Avoid dense vertical stripes along the cylinder wall.
                if contact or settings.ground_shape=='CUBE' or len(face)>4:
                    batch(outline+[outline[0]],(*color,.85 if contact else .45),'LINE_STRIP')
        else:
            if rectangle:
                outline=polygon(corners) if corners else []
            elif triangle:
                outline=polygon(floor_triangle(result['points'],ids,ground['normal'])) if all(uid in result['points'] for uid in ids) else []
            else:
                outline=polygon([location(-radius,-radius),location(radius,-radius),location(radius,radius),location(-radius,radius)])
            if len(outline)>=3:
                batch(outline,(.25,.7,1,settings.ground_opacity),'TRI_FAN')
                batch(outline+[outline[0]],(.25,.7,1,.5),'LINE_STRIP')
            for segment in ([] if triangle or rectangle else ([location(0,-radius),location(0,radius)],[location(-radius,0),location(radius,0)])):
                clipped=polygon(segment)
                if len(clipped)>=2:batch(clipped,(.3,.75,1,.3),'LINE_STRIP')
        if rectangle:
            for label,point in zip('ABCD',corners):
                q=rotation@(point-center)
                if q.z<=1e-6:continue
                u=.5+f*q.x/q.z/image.width;v=.5+f*q.y/q.z/image.height
                if not (0<=u<=1 and 0<=v<=1):continue
                x,y=view.view_to_region(u,1-v,clip=False)
                ring=[(x+3*math.cos(k*math.tau/16),y+3*math.sin(k*math.tau/16)) for k in range(17)]
                batch(ring,(.4,.8,1,.9),'LINE_STRIP')
                blf.size(0,20)
                position=inset_label((x,y),outline,*blf.dimensions(0,label))
                if position is None:continue
                lx,ly=position
                blf.color(0,0,0,0,.9);blf.position(0,lx+1,ly-1,0);blf.draw(0,label)
                blf.color(0,.65,.9,1,1);blf.position(0,lx,ly,0);blf.draw(0,label)
    if settings.floor_defined and not ground:
        ids=[next((p.uid for p in settings.points if p.name==getattr(settings,k)),None) for k in ('floor_a','floor_b','floor_c')]
        if all(uid in result['points'] for uid in ids):
            triangle=[project(result['points'][uid]) for uid in ids]
            if all(p is not None for p in triangle):
                batch(triangle,(.25,.7,1,.12),'TRIS')
                batch(triangle+[triangle[0]],(.25,.7,1,.8),'LINE_STRIP')
    from .axis_midlines import preview_pairs
    for line in preview_pairs(settings,result):
        clipped=project_polygon(line,rotation,center,f,image.width,image.height,view)
        if len(clipped)>=2:batch(clipped,(1,1,1,.25),'LINE_STRIP')
        midpoint=Vector(line.mean(axis=0));q=rotation@(midpoint-center)
        if q.z<=1e-6:continue
        u=.5+f*q.x/q.z/image.width;v=.5+f*q.y/q.z/image.height
        if not (0<=u<=1 and 0<=v<=1):continue
        x,y=view.view_to_region(u,1-v,clip=False)
        ring=[(x+4*math.cos(k*math.tau/24),y+4*math.sin(k*math.tau/24)) for k in range(25)]
        batch(ring,(1,1,1,.5),'LINE_STRIP')
    connectors=axis_projection_connectors(settings,result)
    if connectors:
        color=AXIS_COLORS[settings.axis_direction]
        old_width=gpu.state.line_width_get()
        try:
            gpu.state.line_width_set(1)
            for start,end in connectors:
                clipped=project_polygon([start,end],rotation,center,f,image.width,image.height,view)
                if len(clipped)>=2:
                    # Polygon clipping may duplicate segment endpoints.
                    a,b=max(((a,b) for a in clipped for b in clipped),
                            key=lambda pair:(Vector(pair[1])-Vector(pair[0])).length_squared)
                    dashes=dashed_segment(a,b)
                    if dashes:batch(dashes,(*color[:3],.28))
                q=rotation@(end-center)
                if q.z<=1e-6:continue
                u=.5+f*q.x/q.z/image.width;v=.5+f*q.y/q.z/image.height
                if not (0<=u<=1 and 0<=v<=1):continue
                x,y=view.view_to_region(u,1-v,clip=False)
                ring=[(x+4*math.cos(k*math.tau/24),y+4*math.sin(k*math.tau/24)) for k in range(25)]
                batch(ring,(*color[:3],.4),'LINE_STRIP')
        finally:gpu.state.line_width_set(old_width)
    segment=axis_segment(settings,result)
    if segment:
        clipped=project_polygon(segment,rotation,center,f,image.width,image.height,view)
        if len(clipped)>=2:
            old_width=gpu.state.line_width_get()
            try:
                gpu.state.line_width_set(2)
                batch(clipped,AXIS_COLORS[settings.axis_direction],'LINE_STRIP')
            finally:gpu.state.line_width_set(old_width)
    anchor=project((0,0,0))
    if anchor is None:return
    depth=(rotation@(-center)).z
    size=50*depth/(f*max(context.space_data.zoom[0],1e-6))
    old_width=gpu.state.line_width_get()
    try:
        gpu.state.line_width_set(2)
        for axis,color,label in [((1,0,0),(1,.2,.15,1),'X'),((0,1,0),(.25,1,.3,1),'Y'),((0,0,1),(.3,.55,1,1),'Z')]:
            end=project(Vector(axis)*size)
            if end is None:continue
            batch([anchor,end],color)
            blf.size(0,13);blf.color(0,*color);blf.position(0,end[0]+4,end[1]+4,0);blf.draw(0,label)
    finally:gpu.state.line_width_set(old_width)
