"""Rigid orientation only: camera projection and reconstructed shape are preserved."""
import copy
import numpy as np

def calibration_fingerprint(project):
    from .solver import fingerprint
    return fingerprint({k:v for k,v in project.items() if k!='axes'})

def ground_patch(points,ids,normal):
    references=np.array([points[uid] for uid in ids],dtype=float)
    references[:,normal]=0
    # Viewer primitives are centered on the defined origin; markers set only scale.
    center=np.zeros(3)
    span=max(np.linalg.norm(a-b) for a in references for b in references)
    return dict(normal=normal,planar=[i for i in range(3) if i!=normal],
                center=center.tolist(),radius=max(float(span)*.25,1e-6))

def frame(cloud,settings):
    if settings.get('axis_method')=='MIDPOINTS':
        from .axis_midlines import prepare
        return frame(*prepare(cloud,settings))
    if settings.get('floor_method')=='RECTANGLE':
        from .rectangle_floor import prepare
        return frame(*prepare(cloud,settings))
    def point(key):
        uid=settings.get(key)
        if uid not in cloud:raise ValueError('Choose a reconstructed marker for '+key.replace('_',' ')+'.')
        return np.asarray(cloud[uid],dtype=float)
    def unit(v,label):
        length=np.linalg.norm(v)
        if length<1e-8:raise ValueError(label+' markers are coincident.')
        return v/length
    midpoint_active=bool(settings.get('axis_midpoint_origin') and settings.get('a') and settings.get('b') and settings.get('floor_method')!='GUIDES')
    if settings.get('floor_method')=='GUIDES':
        a=np.asarray(settings['guide_center']);b=a+np.asarray(settings['guide_heading'])
    elif settings.get('floor') and not (settings.get('a') and settings.get('b')):
        f1,f2,f3=[point(k) for k in ('floor_a','floor_b','floor_c')]
        edge=unit(f2-f1,'Floor');other=unit(f3-f1,'Floor')
        normal=np.cross(edge,other)
        if np.linalg.norm(normal)<.01:raise ValueError('Floor markers are nearly collinear. Choose a wider triangle.')
        normal=unit(normal,'Floor')
        if settings.get('flip_floor'):normal=-normal
        normal_axis=settings.get('floor_normal','Z')
        axis=settings.get('axis','X')
        if normal_axis not in {'X','Y','Z'} or axis not in {'X','Y','Z'} or axis==normal_axis:
            raise ValueError('The floor normal and second axis must be different axes.')
        target=np.eye(3)['XYZ'.index(normal_axis)]
        cross=np.cross(normal,target);cosine=float(np.clip(normal@target,-1,1))
        if cosine < -1+1e-10:
            # Deterministic half-turn when the floor normal is exactly opposite.
            tangent=np.eye(3)['XYZ'.index(axis)]
            rotation=2*np.outer(tangent,tangent)-np.eye(3)
        else:
            skew=np.array([[0,-cross[2],cross[1]],[cross[2],0,-cross[0]],[-cross[1],cross[0],0]])
            rotation=np.eye(3)+skew+skew@skew/(1+cosine)
        a=(f1+f2+f3)/3
        b=a+rotation.T@np.eye(3)['XYZ'.index(axis)]
    else:a,b=point('a'),point('b')
    direction=unit(b-a,'Axis')
    origins=settings.get('origins')
    if midpoint_active:
        origin=(a+b)/2
    elif origins is not None:
        if len(origins) not in (2,3,4) or len(set(origins))!=len(origins):
            raise ValueError('Choose two, three or four different origin markers.')
        if any(uid not in cloud for uid in origins):
            raise ValueError('Every origin marker must be selected and reconstructed.')
        origin=np.mean([np.asarray(cloud[uid],dtype=float) for uid in origins],axis=0)
    else:
        origin=point('origin') if settings.get('origin') else (a+b)/2
    axis=settings.get('axis','X')
    if axis not in {'X','Y','Z'}:raise ValueError('Choose X, Y or Z for the axis.')
    if settings.get('reverse') and (settings.get('a') and settings.get('b') or settings.get('floor_method')=='GUIDES'):direction=-direction
    notes=[]
    if settings.get('floor'):
        if settings.get('floor_method')=='GUIDES':
            f1=np.asarray(settings['guide_center']);f2=f1+np.asarray(settings['guide_heading']);f3=f1+np.asarray(settings['guide_other'])
        else:f1,f2,f3=[point(k) for k in ('floor_a','floor_b','floor_c')]
        edge=unit(f2-f1,'Floor');other=unit(f3-f1,'Floor')
        normal=np.cross(edge,other)
        if np.linalg.norm(normal)<.01:raise ValueError('Floor markers are nearly collinear. Choose a wider triangle.')
        z=unit(normal,'Floor')
        if settings.get('flip_floor'):z=-z
        if 'floor_normal' in settings:
            normal_axis=settings['floor_normal']
            if normal_axis not in 'XYZ' or normal_axis==axis:
                raise ValueError('The floor normal and second axis must be different axes.')
            heading=direction-z*np.dot(direction,z)
            if np.linalg.norm(heading)<.01:
                raise ValueError('The second-axis line must run along the floor, not perpendicular to it.')
            heading=unit(heading,'Second axis')
            rows=[None,None,None]
            rows['XYZ'.index(normal_axis)]=z;rows['XYZ'.index(axis)]=heading
            missing=next(i for i,r in enumerate(rows) if r is None)
            rows[missing]=np.cross(rows[(missing+1)%3],rows[(missing+2)%3])
            rotation=np.stack(rows)
            floor_center=(f1 if settings.get('floor_method')=='GUIDES' else (f1+f2+f3)/3)+z*float(settings.get('floor_height',0))
            assigned=bool(midpoint_active or origins is not None or settings.get('origin'))
            if assigned:
                origin=origin-z*np.dot(origin-floor_center,z)
            else:
                offsets=np.asarray(settings.get('origin_offset',[0,0,0]),dtype=float).copy()
                offsets['XYZ'.index(normal_axis)]=0
                origin=floor_center+rotation.T@offsets
            if abs(np.dot(direction,z))>.01:
                notes.append('Second-axis line projected onto the floor.')
            return rotation,origin,notes
        if axis=='Z':
            if abs(np.dot(direction,z))<np.cos(np.deg2rad(10)):
                raise ValueError('The Z line must be approximately perpendicular to the floor (within 10 degrees).')
            if np.dot(direction,z)<0:
                raise ValueError('The Z line points below the floor. Reverse the axis or flip the floor.')
            x=unit(edge-z*np.dot(edge,z),'Floor');y=np.cross(z,x)
        else:
            projected=direction-z*np.dot(direction,z)
            if np.linalg.norm(projected)<.01:raise ValueError('An X or Y line cannot be perpendicular to the floor.')
            heading=unit(projected,'Axis')
            if abs(np.dot(direction,z))>.01:notes.append('Axis line projected onto the floor to keep the floor horizontal.')
            if axis=='X':x=heading;y=np.cross(z,x)
            else:y=heading;x=np.cross(y,z)
        if abs(np.dot(origin-f1,z))>1e-6:
            notes.append('Floor is horizontal; its height is relative to the chosen origin. Use a floor marker as origin for Z = 0.')
    else:
        # A line cannot determine roll; retain a deterministic nearby world
        # reference. A floor triangle supplies the missing physical reference.
        reference=np.eye(3)[np.argmin(abs(direction))]
        if axis=='X':
            x=direction;y=unit(reference-x*np.dot(reference,x),'Reference');z=np.cross(x,y)
        elif axis=='Y':
            y=direction;z=unit(reference-y*np.dot(reference,y),'Reference');x=np.cross(y,z)
        else:
            z=direction;x=unit(reference-z*np.dot(reference,z),'Reference');y=np.cross(z,x)
        notes.append('Axis line fixes direction only. Add a floor triangle to define rotation around the line.')
    rotation=np.stack((x,y,z))
    if settings.get('floor_method')=='NONE':
        angle=float(settings.get('floor_tilt',0))+(np.pi if settings.get('flip_floor') else 0)
        # World rotation around the already aligned direction leaves that direction fixed.
        normal=np.eye(3)['XYZ'.index(axis)]
        cross=np.array([[0,-normal[2],normal[1]],[normal[2],0,-normal[0]],[-normal[1],normal[0],0]])
        tilt=np.eye(3)*np.cos(angle)+(1-np.cos(angle))*np.outer(normal,normal)+np.sin(angle)*cross
        rotation=tilt@rotation
    return rotation,origin,notes

def direction_floor(base,project,axes):
    spec=axes['floor_guides'];uid=spec['image_id']
    camera=base['cameras'].get(uid)
    image=next((i for i in project['images'] if i['id']==uid),None)
    if not camera or not image:raise ValueError('Select a calibrated reference image for the floor guides.')
    if spec.get('missing'):raise ValueError('A linked floor endpoint has no placed mark or valid calibrated projection in the reference image. Relink it or detach it.')
    points=np.asarray(spec['points'],dtype=float).reshape(8,2)
    # Normalized editor coordinates use v-up; calibration pixels use y-down.
    pixels=np.column_stack((points[:,0]*image['width']-.5,(1-points[:,1])*image['height']-.5,np.ones(8)))
    focal=camera['focal_px'];rotation=np.asarray(camera['world_to_camera'])
    directions=[]
    for start in (0,4):
        p=pixels[start:start+4]
        if any(np.linalg.norm(p[i,:2]-p[i+1,:2])<8 for i in (0,2)):
            raise ValueError('Each floor guide must be at least 8 pixels long.')
        lines=[np.cross(p[i],p[i+1]) for i in (0,2)]
        lines=[line/np.linalg.norm(line[:2]) for line in lines]
        v=np.cross(*lines)
        if np.linalg.norm(v)<1e-7:raise ValueError('Use two distinct edges for each floor direction.')
        ray=np.array([(v[0]-(image['width']-1)/2*v[2])/focal,(v[1]-(image['height']-1)/2*v[2])/focal,v[2]])
        ray/=np.linalg.norm(ray)
        if ray[np.argmax(abs(ray))]<0:ray=-ray
        directions.append(rotation.T@ray)
    a,b=directions;normal=np.cross(a,b)
    if np.linalg.norm(normal)<np.sin(np.deg2rad(5)):
        raise ValueError('The two floor directions are too similar. Use more widely separated directions.')
    # Prefer an upward-facing normal in the reference camera; Flip remains available.
    if normal@(rotation.T@np.array([0.,-1.,0.]))<0:b=-b
    if axes.get('guide_reverse_a'):a=-a
    if axes.get('guide_reverse_b'):b=-b
    anchor=axes.get('floor_anchor')
    if anchor and anchor not in base['points']:raise ValueError('Choose a reconstructed floor height marker.')
    center=np.asarray(base['points'][anchor]) if anchor else np.mean(list(base['points'].values()),axis=0)
    return dict(guide_center=center.tolist(),guide_heading=a.tolist(),guide_other=b.tolist())


def apply(result,project):
    from .solver import fingerprint
    if result.get('calibration_fingerprint')!=calibration_fingerprint(project):
        raise ValueError('Solve first: images, marks, lenses or scale changed. Orientation alone can be applied without solving again.')
    updated=copy.deepcopy(result)
    error=updated.pop('orientation_error',None)
    if error:
        updated['warnings']=[v for v in updated.get('warnings',[]) if v!='Orientation not applied: '+error]
    base=updated['alignment_base']
    axes=copy.deepcopy(project.get('axes',{}))
    if axes.get('enabled') and axes.get('floor_method')=='GUIDES':
        axes.update(direction_floor(base,project,axes))
    rotation=np.eye(3);origin=np.zeros(3);notes=[]
    if axes.get('enabled'):
        if axes.get('version')!=2:raise ValueError('Select the two axis markers to use the new orientation controls.')
        if axes.get('floor') and axes.get('floor_method')!='GUIDES' and not all(axes.get(k) for k in ('floor_a','floor_b','floor_c')):
            raise ValueError('Select all three floor markers, or clear all three fields for no floor.')
        rotation,origin,notes=frame(base['points'],axes)
    updated['points']={uid:(rotation@(np.asarray(p)-origin)).tolist() for uid,p in base['points'].items()}
    updated['cameras']=copy.deepcopy(base['cameras'])
    for camera in updated['cameras'].values():
        camera['center']=(rotation@(np.asarray(camera['center'])-origin)).tolist()
        camera['world_to_camera']=(np.asarray(camera['world_to_camera'])@rotation.T).tolist()
    updated['orientation_notes']=notes
    updated['orientation_preview']=bool(axes.get('enabled'))
    updated.pop('ground_preview',None)
    if axes.get('enabled') and axes.get('floor') and 'floor_normal' in axes:
        n='XYZ'.index(axes['floor_normal'])
        if axes.get('floor_method')=='GUIDES':
            center=np.zeros(3)
            cloud=np.asarray(list(updated['points'].values()));radius=max(float(np.median(np.linalg.norm(cloud-np.median(cloud,axis=0),axis=1)))*.25,1e-6)
            updated['ground_preview']=dict(normal=n,planar=[i for i in range(3) if i!=n],center=center.tolist(),radius=radius,method='GUIDES')
        elif axes.get('floor_method')=='RECTANGLE':
            updated['ground_preview']=ground_patch(updated['points'],[axes['floor_'+k] for k in 'abcd'],n)
            updated['ground_preview']['method']='RECTANGLE'
        else:updated['ground_preview']=ground_patch(updated['points'],[axes[k] for k in ('floor_a','floor_b','floor_c')],n)
    if axes.get('enabled') and axes.get('floor_method')=='NONE':
        n='XYZ'.index(axes.get('viewer_normal','Z'))
        span=np.linalg.norm(np.asarray(updated['points'][axes['b']])-updated['points'][axes['a']])
        center=np.zeros(3);center[n]=float(axes.get('floor_height',0))
        updated['ground_preview']=dict(normal=n,planar=[i for i in range(3) if i!=n],center=center.tolist(),radius=max(float(span)*.25,1e-6),method='NONE')
    updated['fingerprint']=fingerprint(project)
    return updated


def geometry_fingerprint(project):
    from .solver import fingerprint
    return fingerprint({k:v for k,v in project.items() if k not in ('axes','scale')})


def apply_scale(result,project):
    # Immutable reference prevents repeated rescaling from accumulating drift.
    valid=result.get('geometry_fingerprint')==geometry_fingerprint(project)
    if not valid:
        raise ValueError('Images, marks or solve settings changed. Solve again before applying scale.')
    updated=copy.deepcopy(result)
    reference=updated.setdefault('scale_reference',copy.deepcopy(updated['alignment_base']))
    scale=project.get('scale',{})
    a,b=scale.get('a'),scale.get('b')
    if a not in reference['points'] or b not in reference['points'] or a==b:
        raise ValueError('Choose two different reconstructed markers for scale.')
    measured=np.linalg.norm(np.asarray(reference['points'][a])-reference['points'][b])
    distance=float(scale.get('distance',0))
    if measured<1e-10 or not np.isfinite(distance) or distance<=0:
        raise ValueError('Use distinct positions and a positive known distance.')
    factor=distance/measured
    base=copy.deepcopy(reference)
    base['points']={uid:(np.asarray(point)*factor).tolist() for uid,point in reference['points'].items()}
    for camera in base['cameras'].values():
        camera['center']=(np.asarray(camera['center'])*factor).tolist()
    updated['alignment_base']=base
    updated['calibration_fingerprint']=calibration_fingerprint(project)
    updated['metric']=True
    # Legacy orientation is already baked into its stored base.
    if project.get('axes',{}).get('enabled') and project['axes'].get('version')!=2:
        from .solver import fingerprint
        updated.update(copy.deepcopy(base))
        updated['fingerprint']=fingerprint(project)
        return updated
    return apply(updated,project)


def preserve_calibration(result,project,error):
    """Orientation is optional post-processing; never lose a solved calibration."""
    from .solver import fingerprint
    updated=copy.deepcopy(result)
    previous=updated.get('orientation_error')
    updated['warnings']=[v for v in updated.get('warnings',[]) if v!='Orientation not applied: '+str(previous)]
    updated['orientation_error']=str(error)
    updated['warnings'].append('Orientation not applied: '+str(error))
    updated['orientation_preview']=False
    updated.pop('ground_preview',None)
    updated['orientation_notes']=[]
    for key in ('points','cameras'):updated[key]=copy.deepcopy(updated['alignment_base'][key])
    updated['fingerprint']=fingerprint(project)
    return updated
