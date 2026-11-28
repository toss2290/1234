"""Image-fit diagnostics, not a confidence or depth-accuracy estimate."""
from .i18n import iface as _ir_iface
import math
import json
COLORS={'GOOD':(.2,.85,.3,1),'OKAY':(1,.7,.1,1),'BAD':(1,.2,.15,1),'UNKNOWN':(.5,.5,.5,1)}
_icons=None
_cache=None

def classify(error,tolerance,poor=None):
    if poor is None:poor=2*tolerance
    return 'GOOD' if error<=tolerance else 'OKAY' if error<=poor else 'BAD'

def summarize(reports,tolerance,poor=None):
    if not reports:return ('UNKNOWN',None)
    rms=math.sqrt(sum(r['error_px']**2 for r in reports)/len(reports))
    rejected=sum(not r['used'] and not r.get('checkpoint') for r in reports)
    status=classify(rms,tolerance,poor)
    if rejected/len(reports)>=.25:status='BAD'
    elif rejected and status=='GOOD':status='OKAY'
    return status,rms

def evaluate(result,tolerance,poor=None):
    photos={};points={};marks={}
    for r in result['reports']:
        photos.setdefault(r['image_id'],[]).append(r)
        points.setdefault(r['point_id'],[]).append(r)
        marks[(r['image_id'],r['point_id'])]='BAD' if not r['used'] and not r.get('checkpoint') else classify(r['error_px'],tolerance,poor)
    return dict(photos={k:summarize(v,tolerance,poor) for k,v in photos.items()},points={k:summarize(v,tolerance,poor) for k,v in points.items()},marks=marks)

def inspection_result(settings):
    """Last-fit reports remain inspectable after moving/removing marks, not valid geometry."""
    from .addon import digest,project
    from .orientation import calibration_fingerprint
    from .calibration_guides import compatible
    if not settings.solution:return None,False
    result=json.loads(settings.solution)
    payload=project(settings,include_orientation=False)
    exact=(result.get('calibration_fingerprint')==calibration_fingerprint(payload)
           if 'calibration_fingerprint' in result else result.get('fingerprint')==digest(settings))
    if exact or compatible(result,payload):return result,False
    # Inspection is a historical snapshot, independent of calibration validity.
    # A new/renamed/disabled mark must not erase diagnostics for all other marks.
    # Only existing image/point identities with a surviving observation qualify;
    # new observations have no old report and therefore remain ungraded.
    images={i['id'] for i in payload['images']}
    points={p['id'] for p in payload['points']}
    marks={(o['image_id'],o['point_id']) for o in payload['observations']
           if o['point_id'] in points and o['image_id'] in images}
    result['reports']=[r for r in result['reports'] if (r['image_id'],r['point_id']) in marks]
    return result,True


def diagnostics(settings):
    global _cache
    from .addon import project
    key=(settings.solution,json.dumps(project(settings,include_orientation=False),sort_keys=True),settings.color_good,settings.color_poor)
    if _cache is not None and _cache[0]==key:return _cache[1]
    result,stale=inspection_result(settings)
    data=evaluate(result,settings.color_good,settings.color_poor) if result else dict(photos={},points={},marks={})
    data['stale']=stale
    _cache=(key,data)
    return data


def badge(layout,value):
    status,rms=value
    label=f'{rms:.1f}px' if rms is not None else '—'
    layout.label(text=_ir_iface(label),icon_value=_icons[status].icon_id if _icons else 0)

def register():
    global _icons
    import bpy.utils.previews
    _icons=bpy.utils.previews.new()
    for name,color in dict(COLORS,ORIENTATION=(.35,.75,1,1)).items():
        icon=_icons.new(name);icon.icon_size=(16,16)
        icon.icon_pixels_float=[component for y in range(16) for x in range(16) for component in (color if (x-7.5)**2+(y-7.5)**2<42 else (0,0,0,0))]

def unregister():
    global _icons,_cache
    import bpy.utils.previews
    if _icons is not None:bpy.utils.previews.remove(_icons)
    _icons=None;_cache=None


def orientation_icon():
    return _icons['ORIENTATION'].icon_id if _icons else 0
