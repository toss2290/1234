"""Four-corner floor fitting without changing the reconstructed geometry."""
import numpy as np

def corners(cloud,axes):
    ids=[axes.get('floor_'+key) for key in 'abcd']
    if len(set(ids))!=4 or any(uid not in cloud for uid in ids):
        raise ValueError('Select four different reconstructed corners in order A, B, C, D.')
    return np.asarray([cloud[uid] for uid in ids],dtype=float)

def heading(points,axes):
    if axes.get('rectangle_heading','CORNERS')=='MIDPOINTS':
        if axes.get('rectangle_edges','AB_CD')=='AB_CD':
            return (points[0]+points[1])/2,(points[2]+points[3])/2
        return (points[1]+points[2])/2,(points[3]+points[0])/2
    a=axes.get('rectangle_start','A');b=axes.get('rectangle_end','B')
    if a==b:raise ValueError('Choose two different corners for the heading.')
    return points['ABCD'.index(a)],points['ABCD'.index(b)]

def prepare(cloud,axes):
    points=corners(cloud,axes);center=points.mean(axis=0)
    _,singular,vh=np.linalg.svd(points-center,full_matrices=False)
    if singular[0]<1e-8 or singular[1]<singular[0]*.01:
        raise ValueError('The four floor corners are nearly collinear. Choose a wider rectangle.')
    normal=vh[-1]
    ordered=sum((np.cross(points[i]-center,points[(i+1)%4]-center) for i in range(4)),np.zeros(3))
    if np.dot(normal,ordered)<0:normal=-normal
    projected=points-np.outer((points-center)@normal,normal)
    turns=[np.dot(np.cross(projected[(i+1)%4]-projected[i],projected[(i+2)%4]-projected[(i+1)%4]),normal) for i in range(4)]
    if min(turns)<=singular[0]**2*1e-6:
        raise ValueError('Select the corners around the rectangle in order A, B, C, D, without crossing edges.')
    tangent=projected[1]-projected[0];tangent/=np.linalg.norm(tangent)
    other=np.cross(normal,tangent)
    # Reuse the existing orientation machinery with a triangle whose centroid
    # and normal exactly match the four-point best-fit plane.
    triangle=[center+tangent,center+other,center-tangent-other]
    start,end=heading(points,axes)
    augmented=dict(cloud);settings=dict(axes)
    for name,value in zip(('floor_a','floor_b','floor_c','a','b'),triangle+[start,end]):
        key=object();augmented[key]=value;settings[name]=key
    settings['floor_method']='MARKERS'
    return augmented,settings

def preview_heading(settings,result):
    names={p.name:p.uid for p in settings.points}
    axes={key:getattr(settings,key) for key in ('rectangle_heading','rectangle_edges','rectangle_start','rectangle_end')}
    axes.update({'floor_'+key:names.get(getattr(settings,'floor_'+key)) for key in 'abcd'})
    try:return heading(corners(result.get('points',{}),axes),axes)
    except (ValueError,KeyError):return []

def ordered_indices(points):
    """Keep valid winding; otherwise sort around the fitted plane, retaining A."""
    points=np.asarray(points,dtype=float);center=points.mean(axis=0)
    _,singular,vh=np.linalg.svd(points-center,full_matrices=False)
    if singular[0]<1e-8 or singular[1]<singular[0]*.01:return None
    xy=(points-center)@vh[:2].T
    def convex(order):
        p=xy[order];edges=np.roll(p,-1,axis=0)-p
        turns=edges[:,0]*np.roll(edges[:,1],-1)-edges[:,1]*np.roll(edges[:,0],-1)
        epsilon=singular[0]**2*1e-6
        return np.all(turns>epsilon) or np.all(turns < -epsilon)
    original=[0,1,2,3]
    if convex(original):return original
    order=list(np.argsort(np.arctan2(xy[:,1],xy[:,0])))
    pivot=order.index(0);order=order[pivot:]+order[:pivot]
    if not convex(order):return None
    reverse=[order[0],*reversed(order[1:])]
    # Preserve B when it is adjacent to A; otherwise retain as many slots as possible.
    return min((order,reverse),key=lambda candidate:(candidate[1]!=1,sum(i!=j for i,j in enumerate(candidate)),tuple(candidate)))

def reorder_slots(settings):
    if settings.floor_method!='RECTANGLE' or not settings.solution:return False
    import json
    names=[getattr(settings,'floor_'+k) for k in 'abcd']
    if not all(names) or len(set(names))!=4:return False
    ids={p.name:p.uid for p in settings.points}
    try:
        cloud=json.loads(settings.solution)['alignment_base']['points']
        order=ordered_indices([cloud[ids[name]] for name in names])
    except (ValueError,KeyError,TypeError):return False
    if order is None or order==[0,1,2,3]:return False
    # One atomic reference edit, within the existing picker/field undo operation.
    # ID-property assignment avoids nested RNA update callbacks on partial orders.
    for key,index in zip('abcd',order):settings['floor_'+key]=names[index]
    return True
