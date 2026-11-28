"""Heading between the midpoints of two independent marker pairs."""
import numpy as np

FIELDS=('axis_line_a','axis_line_b','axis_line_c','axis_line_d')

def active(s):
    return s.floor_method=='MARKERS' and getattr(s,'axis_method','MARKERS')=='MIDPOINTS'

def complete(s):
    names={p.name for p in s.points}
    return all(getattr(s,k) and getattr(s,k) in names for k in FIELDS)

def pairs(cloud,ids):
    if len(set(ids))!=4 or any(uid not in cloud for uid in ids):
        raise ValueError('Select four different reconstructed markers for the two lines.')
    points=np.asarray([cloud[uid] for uid in ids],dtype=float)
    if any(np.linalg.norm(points[i+1]-points[i])<1e-8 for i in (0,2)):
        raise ValueError('Each line needs two markers at different positions.')
    return [points[:2],points[2:]]

def prepare(cloud,settings):
    lines=pairs(cloud,settings.get('axis_lines',[]))
    start,end=[line.mean(axis=0) for line in lines]
    if np.linalg.norm(end-start)<1e-8:
        raise ValueError('The two lines have the same midpoint. Choose separated midpoints.')
    augmented=dict(cloud);axes=dict(settings)
    axes.pop('axis_method',None)
    for key,value in (('a',start),('b',end)):
        uid=object();augmented[uid]=value;axes[key]=uid
    return augmented,axes

def preview_pairs(settings,result):
    if not active(settings):return []
    names={p.name:p.uid for p in settings.points}
    try:return pairs(result.get('points',{}),[names.get(getattr(settings,k)) for k in FIELDS])
    except (ValueError,KeyError):return []
