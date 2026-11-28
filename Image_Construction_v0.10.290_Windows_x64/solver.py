"""Sparse rigid-scene reconstruction. Coordinates: OpenCV, pixels from top-left.

Only numeric input is accepted. No Blender APIs or file access in the solver.
Camera 0 is fixed; camera 1 translation has unit length to remove scale gauge.
"""
import itertools
import math
import hashlib
import json
import numpy as np
from .opencv_native import cv2
from scipy.optimize import least_squares
from scipy.sparse import lil_matrix
from .solve_limits import SearchControl, SearchPaused, AttemptStalled


class ReconstructionError(ValueError):
    pass


def fingerprint(project):
    return hashlib.sha256(json.dumps(project,sort_keys=True,allow_nan=False).encode()).hexdigest()


def intrinsic(image):
    f=float(image['focal_px'])
    return np.array([[f,0,(image['width']-1)/2],[0,f,(image['height']-1)/2],[0,0,1.]])


def project_point(x,pose,image):
    r,t=pose
    q=r@np.asarray(x)+t
    k=intrinsic(image)
    z=q[2] if abs(q[2])>1e-9 else 1e-9
    return q[:2]/z*image['focal_px']+k[:2,2],q[2]


def reference_size(im):
    return max(im.get('content_width',im['width']),im.get('content_height',im['height']))


def validate(project):
    images={im['id']:dict(im) for im in project.get('images',[]) if im.get('enabled',True)}
    for number,im in enumerate(project.get('images',[]),1):
        if im['id'] in images:images[im['id']]['diagnostic_label']=f'Image {number}'
    points={p['id']:p for p in project.get('points',[])}
    if len(images)!=sum(im.get('enabled',True) for im in project.get('images',[])) or len(points)!=len(project.get('points',[])):
        raise ReconstructionError('Image and marker IDs must be unique.')
    if not 2<=len(images)<=24:
        raise ReconstructionError('Enable 2–24 images for this version.')
    if not 8<=len(points)<=500:
        raise ReconstructionError('Create at least 8 matching markers (maximum 500). Spread them across the object and its depth.')
    names=[p.get('name','').strip() for p in points.values()]
    if any(not n for n in names) or len(set(names))!=len(names):
        raise ReconstructionError('Give every marker a unique, non-empty name before solving.')
    for im in images.values():
        for key in ('width','height'):
            value=im.get(key,0)
            if not isinstance(value,(float,int)) or not math.isfinite(value) or value<=0:
                raise ReconstructionError('Every image needs valid dimensions.')
        if im.get('lens_mode')=='UNKNOWN':
            im['focal_px']=.8*reference_size(im)
        if not isinstance(im.get('focal_px'),(float,int)) or not math.isfinite(im['focal_px']):
            raise ReconstructionError('Known and approximate lenses need a valid focal length.')
        if not .05*reference_size(im)<im['focal_px']<30*reference_size(im):
            raise ReconstructionError(f"Check the lens value for {im['name']}.")
    obs={}
    for o in project.get('observations',[]):
        if not o.get('enabled',True) or o['image_id'] not in images:
            continue
        if o['point_id'] not in points:
            raise ReconstructionError('A mark references a missing marker.')
        key=(o['image_id'],o['point_id'])
        if key in obs:
            raise ReconstructionError('A marker can only be marked once in each image.')
        xy=np.asarray(o['xy'],dtype=float)
        im=images[key[0]]
        if xy.shape!=(2,) or not np.isfinite(xy).all() or not (0<=xy[0]<=im['width']-1 and 0<=xy[1]<=im['height']-1):
            raise ReconstructionError('A mark is outside its image or contains invalid coordinates.')
        obs[key]=xy
    threshold=float(project.get('threshold',3.))
    angle=float(project.get('min_angle',1.))
    if not math.isfinite(threshold) or not .25<=threshold<=100 or not math.isfinite(angle) or not .1<=angle<=15:
        raise ReconstructionError('Use an error tolerance of 0.25–100 pixels and a minimum angle of 0.1–15 degrees.')
    for iid,im in images.items():
        xy=np.array([v for (i,p),v in obs.items() if i==iid and not points[p].get('checkpoint',False)])
        minimum=4 if im.get('lens_mode','KNOWN')=='KNOWN' else 6
        if len(xy)<minimum:
            raise ReconstructionError(f"{im['name']} needs at least {minimum} fitting markers shared with other images. Four/five-marker fallback requires a known lens.")
        if np.ptp(xy[:,0])<im.get('content_width',im['width'])*.12 or np.ptp(xy[:,1])<im.get('content_height',im['height'])*.12:
            raise ReconstructionError(f"Spread markers over more of {im['name']}; they are clustered or nearly on a line.")
    fitting={i:{pid for j,pid in obs if j==i and not points[pid].get('checkpoint',False)} for i in images}
    seen={pid:sum(pid in ids for ids in fitting.values()) for pid in points}
    for iid,ids in fitting.items():
        minimum=4 if images[iid].get('lens_mode','KNOWN')=='KNOWN' else 6
        if sum(seen[pid]>1 for pid in ids)<minimum:
            raise ReconstructionError(f"{images[iid]['name']} needs at least {minimum} fitting markers also marked in other enabled images.")
    connected={next(iter(images))}
    while True:
        added={i for i in images if i not in connected and any(fitting[i]&fitting[j] for j in connected)}
        if not added:break
        connected.update(added)
    if len(connected)!=len(images):
        missing=', '.join(images[i]['name'] for i in images if i not in connected)
        raise ReconstructionError('Disconnected image groups: '+missing+'. Add matching markers linking the groups before solving.')
    if not any(len(fitting[a]&fitting[b])>=8 for a,b in itertools.combinations(images,2)):
        raise ReconstructionError('At least two images must share 8 fitting markers. Add matching markers before solving.')
    return images,points,obs,threshold,angle


def normalized(xy,im):
    k=intrinsic(im)
    return (np.asarray(xy)-k[:2,2])/im['focal_px']


def estimate_lenses(images,points,obs,threshold,tick):
    """Multi-view essential constraints; centred principal points, square pixels."""
    free=[i for i,im in images.items() if im.get('lens_mode','KNOWN')!='KNOWN']
    if not free:
        return
    pairs=[]
    pair_reports=[]
    ranked_pairs=sorted(itertools.combinations(images,2),key=lambda pair:sum(not points[p].get('checkpoint') and (pair[0],p) in obs and (pair[1],p) in obs for p in points),reverse=True)
    for a,b in ranked_pairs:
        tick('Estimating lenses from matching marks…')
        shared=[p for p in points if not points[p].get('checkpoint') and (a,p) in obs and (b,p) in obs]
        if len(shared)<8:
            continue
        x=np.array([obs[a,p] for p in shared]); y=np.array([obs[b,p] for p in shared])
        _,hm=cv2.findHomography(x,y,cv2.RANSAC,threshold)
        if hm is not None and hm.sum()>=.92*len(shared):
            pair_reports.append(dict(pair=(a,b),shared=len(shared),inliers=int(hm.sum()),reason='planar'))
            continue
        f,mask=cv2.findFundamentalMat(x,y,cv2.FM_RANSAC,threshold,.999,5000)
        if f is None or f.shape!=(3,3) or mask is None or mask.sum()<8:
            valid=f is not None and f.shape==(3,3) and mask is not None
            pair_reports.append(dict(pair=(a,b),shared=len(shared),inliers=int(mask.sum()) if valid else 0,
                reason='fundamental' if valid else 'unstable',
                rejected=[str(points[p].get('name',p)) for p,good in zip(shared,mask.ravel()) if not good] if valid else []))
            continue
        good=mask.ravel().astype(bool)
        f,_=cv2.findFundamentalMat(x[good],y[good],cv2.FM_8POINT)
        if f is not None and f.shape==(3,3):
            pairs.append((a,b,f))
        else:
            pair_reports.append(dict(pair=(a,b),shared=len(shared),reason='unstable'))
    failed=[i for i in free if not any(i in (a,b) for a,b,_ in pairs)]
    if failed:
        from .overlap_diagnostics import lens_overlap_failure
        error=ReconstructionError(lens_overlap_failure(images,points,obs,failed,pair_reports,threshold))
        error.affected_images=failed
        raise error
    sizes=np.array([reference_size(images[i]) for i in free])
    def residual(x):
        tick('Calibrating unknown lenses…')
        ks={i:intrinsic(im) for i,im in images.items()}
        for i,f in zip(free,np.exp(x)*sizes):
            ks[i][0,0]=ks[i][1,1]=f
        rows=[]
        for a,b,f in pairs:
            e=ks[b].T@f@ks[a]; e/=np.linalg.norm(e)
            eet=e@e.T
            rows.extend((2*eet@e-np.trace(eet)*e).ravel())
        return np.array(rows)
    starts=[np.full(len(free),math.log(v)) for v in (.35,.8,1.8,4.)]
    starts.append(np.log([images[i]['focal_px']/s if images[i].get('lens_mode')=='APPROXIMATE' else .8 for i,s in zip(free,sizes)]).clip(math.log(.151),math.log(7.99)))
    fits=[least_squares(residual,x,bounds=(math.log(.15),math.log(8)),max_nfev=180,gtol=1e-11,ftol=1e-11,xtol=1e-11) for x in starts]
    best=min(fits,key=lambda r:np.dot(r.fun,r.fun))
    singular=np.linalg.svd(best.jac,compute_uv=False)
    if not best.success or singular[-1]<1e-5 or singular[-1]<singular[0]*1e-4 or np.any(np.abs(best.active_mask)):
        raise ReconstructionError('Lens calibration is ambiguous for these views. Add images with different viewing directions and depth, or provide a known lens.')
    for i,f in zip(free,np.exp(best.x)*sizes):
        images[i]['focal_px']=float(f)


def triangulate(observations,poses,images,min_angle):
    rows=[]
    rays=[]
    for iid,xy in observations:
        r,t=poses[iid]
        q=normalized(xy,images[iid])
        projection=np.column_stack((r,t))
        rows.extend((q[0]*projection[2]-projection[0],q[1]*projection[2]-projection[1]))
        ray=r.T@np.array([q[0],q[1],1.])
        rays.append(ray/np.linalg.norm(ray))
    if len(rows)<4:
        return None
    separation=max(math.degrees(math.acos(np.clip(np.dot(a,b),-1,1))) for a,b in itertools.combinations(rays,2))
    if separation<min_angle:
        return None
    _,_,v=np.linalg.svd(rows)
    if abs(v[-1,3])<1e-10:
        return None
    point=v[-1,:3]/v[-1,3]
    if not np.isfinite(point).all() or any(project_point(point,poses[i],images[i])[1]<=1e-6 for i,_ in observations):
        return None
    return point


def _solve_once(project,cancel=None,progress=None,initial=None,*,fixed_focals=(),focal_upper=8.):
    def tick(message):
        if cancel is not None and cancel.is_set():
            raise ReconstructionError('Solve cancelled. The previous reconstruction has been preserved.')
        if progress:
            progress(message)
    images,points,obs,threshold,min_angle=validate(project)
    for im in images.values():
        if im.get('lens_mode','KNOWN') not in ('UNKNOWN','APPROXIMATE','KNOWN'):
            raise ReconstructionError('Invalid lens mode.')
    if initial is None:
        estimate_lenses(images,points,obs,threshold,tick)
    fit=[pid for pid,p in points.items() if not p.get('checkpoint',False)]
    if initial is None:
        tick('Finding a stable starting pair…')
        candidates=[]
        for a,b in itertools.combinations(images,2):
            shared=[p for p in fit if (a,p) in obs and (b,p) in obs]
            if len(shared)>=8:
                candidates.append((len(shared),a,b,shared))
        if not candidates:
            raise ReconstructionError('At least two images must share 8 fitting markers. Check marker names and visibility.')
        best=None
        for _,a,b,shared in sorted(candidates,reverse=True)[:40]:
            tick(f'Checking starting pair with {len(shared)} shared markers…')
            x1=normalized([obs[a,p] for p in shared],images[a])
            x2=normalized([obs[b,p] for p in shared],images[b])
            epsilon=threshold/min(images[a]['focal_px'],images[b]['focal_px'])
            # Pure rotation and mostly planar correspondence sets are ambiguous.
            h,hm=cv2.findHomography(x1,x2,cv2.RANSAC,epsilon)
            if hm is not None and hm.sum()>=.92*len(shared):
                continue
            essential,mask=cv2.findEssentialMat(x1,x2,np.eye(3),method=cv2.RANSAC,prob=.999,threshold=epsilon,maxIters=3000)
            if essential is None:
                continue
            for e in np.asarray(essential).reshape(-1,3,3):
                _,r,t,valid=cv2.recoverPose(e,x1,x2,np.eye(3),mask=mask.copy())
                poses={a:(np.eye(3),np.zeros(3)),b:(r,t.ravel())}
                cloud={}
                used={}
                for pid,good in zip(shared,valid.ravel()):
                    if not good:
                        continue
                    observations=[(a,obs[a,pid]),(b,obs[b,pid])]
                    point=triangulate(observations,poses,images,min_angle)
                    if point is not None and all(np.linalg.norm(project_point(point,poses[i],images[i])[0]-xy)<=threshold*2 for i,xy in observations):
                        cloud[pid]=point
                        used[pid]=observations
                if len(cloud)>=6 and (best is None or len(cloud)>len(best[1])):
                    best=(poses,cloud,a,b)
        if best is None:
            raise ReconstructionError('No stable 3D starting pair. Use more separated views and markers at different depths; check lens values and marker matches. Flat surfaces and pure camera rotation are not supported by this solver.')
        poses,cloud,anchor,second=best
        tick(f'Starting pair solved; {len(cloud)} markers.')
        from .camera_registration import ranked_pending,sparse_pose
        tier=6
        while True:
            changed=False
            for iid,shared in ranked_pending(images,poses,cloud,obs):
                im=images[iid]
                if len(shared)<tier:continue
                xyz=np.array([cloud[p] for p in shared],dtype=float)
                xy=np.array([obs[iid,p] for p in shared],dtype=float)
                tick(f'Adding {im["name"]}: {len(shared)} shared 3D markers…')
                if len(shared)<6:
                    pose=sparse_pose(xyz,xy,im,threshold)
                    if pose is None:continue
                else:
                    ok,rv,tv,inliers=cv2.solvePnPRansac(xyz,xy,intrinsic(im),None,iterationsCount=2000,reprojectionError=threshold*2,confidence=.999,flags=cv2.SOLVEPNP_EPNP)
                    if not ok or inliers is None or len(inliers)<6:continue
                    pose=(cv2.Rodrigues(rv)[0],tv.ravel())
                poses[iid]=pose
                changed=True
                # Triangulate and re-rank after each accepted camera.
                break
            for pid in fit:
                if pid in cloud:
                    continue
                visible=[(iid,obs[iid,pid]) for iid in poses if (iid,pid) in obs]
                if len(visible)<2:
                    continue
                point=triangulate(visible,poses,images,min_angle)
                if point is not None and all(np.linalg.norm(project_point(point,poses[i],images[i])[0]-xy)<=threshold*3 for i,xy in visible):
                    cloud[pid]=point
                    changed=True
            tick(f'Aligned {len(poses)}/{len(images)} images; {len(cloud)} markers.')
            if changed:
                tier=6
            elif tier>4:
                tier-=1
            else:
                break
        missing=[im['name'] for iid,im in images.items() if iid not in poses]
        if missing:
            raise ReconstructionError('Could not align: '+', '.join(missing)+'. Add markers shared with the solved views, check matching labels and lens values.')
    else:
        poses,cloud,anchor,second=initial
        poses={i:(np.array(r,dtype=float),np.array(t,dtype=float)) for i,(r,t) in poses.items()}
        cloud={p:np.array(x,dtype=float) for p,x in cloud.items() if p in fit}
        if set(poses)!=set(images):
            raise ReconstructionError('Initial cameras do not match the enabled images.')
        for iid in images:
            if 'initial_focal_px' in images[iid] and images[iid].get('lens_mode','KNOWN')!='KNOWN':
                images[iid]['focal_px']=images[iid]['initial_focal_px']
    cloud_array=np.array(list(cloud.values()))
    spread=np.linalg.svd(cloud_array-cloud_array.mean(axis=0),compute_uv=False)
    if spread[-1]<spread[0]*.005:
        raise ReconstructionError('The reconstructed markers are nearly planar. Add clear markers at different depths.')
    # Refine poses and structure using only fitting observations. Checkpoints do
    # not affect camera estimates. Keep two camera gauges fixed exactly.
    ids=list(cloud)
    cam_ids=list(poses)
    base_t=poses[second][1]/np.linalg.norm(poses[second][1])
    axis=np.eye(3)[np.argmin(abs(base_t))]
    tangent1=np.cross(base_t,axis); tangent1/=np.linalg.norm(tangent1)
    tangent2=np.cross(base_t,tangent1)
    slices={}
    x0=[]
    for iid in cam_ids:
        if iid==anchor:
            continue
        start=len(x0)
        x0.extend(cv2.Rodrigues(poses[iid][0])[0].ravel())
        x0.extend([0.,0.] if iid==second else poses[iid][1])
        slices[iid]=slice(start,len(x0))
    fixed_focals=set(fixed_focals)
    if not math.isfinite(focal_upper) or not 8<=focal_upper<=40:
        raise ReconstructionError("Invalid internal focal search range.")
    for iid in fixed_focals:
        if iid not in images or not .15*reference_size(images[iid])<images[iid]["focal_px"]<focal_upper*reference_size(images[iid]):
            raise ReconstructionError("An estimated lens is outside the stable search range.")
    lens_indices={}
    for iid in cam_ids:
        if images[iid].get('lens_mode','KNOWN')!='KNOWN' and iid not in fixed_focals:
            lens_indices[iid]=len(x0)
            x0.append(math.log(images[iid]['focal_px']))
    point_offset=len(x0)
    point_indices={pid:point_offset+3*n for n,pid in enumerate(ids)}
    x0.extend(np.array([cloud[p] for p in ids]).ravel())
    fitting=[(i,p,xy) for (i,p),xy in obs.items() if p in cloud]

    def unpack(x):
        for iid,index in lens_indices.items():
            images[iid]['focal_px']=float(np.exp(x[index]))
        current={anchor:poses[anchor]}
        for iid,sl in slices.items():
            values=x[sl]
            r=cv2.Rodrigues(values[:3])[0]
            if iid==second:
                t=base_t+values[3]*tangent1+values[4]*tangent2
                t=t/np.linalg.norm(t)
            else:
                t=values[3:6]
            current[iid]=(r,t)
        xyz={p:x[j:j+3] for p,j in point_indices.items()}
        return current,xyz

    def residual(x,observations):
        tick('Refining cameras and 3D markers…')
        current,xyz=unpack(x)
        return np.array([project_point(xyz[p],current[i],images[i])[0]-xy for i,p,xy in observations]).ravel()

    def optimize(x,observations):
        sparsity=lil_matrix((2*len(observations),len(x)),dtype=int)
        for n,(iid,pid,_) in enumerate(observations):
            if iid in slices:
                sparsity[2*n:2*n+2,slices[iid]]=1
            if iid in lens_indices:
                sparsity[2*n:2*n+2,lens_indices[iid]]=1
            index=point_indices[pid]
            sparsity[2*n:2*n+2,index:index+3]=1
        lower=np.full(len(x),-np.inf); upper=np.full(len(x),np.inf)
        for iid,index in lens_indices.items():
            size=reference_size(images[iid])
            lower[index]=math.log(.15*size); upper[index]=math.log(focal_upper*size)
        control=getattr(progress,'control',None)
        callback=control.refinement_callback(threshold,tick) if control else None
        return least_squares(residual,x,callback=callback,args=(observations,),bounds=(lower,upper),jac_sparsity=sparsity.tocsr(),method='trf',tr_options={'atol':1e-10,'btol':1e-10,'maxiter':1000},loss='soft_l1',f_scale=threshold,x_scale='jac',max_nfev=600 if lens_indices else 180,ftol=1e-8,xtol=1e-8,gtol=1e-8)

    optimized=optimize(np.asarray(x0,dtype=float),fitting)
    poses,cloud=unpack(optimized.x)
    first_errors=np.linalg.norm(residual(optimized.x,fitting).reshape(-1,2),axis=1)
    filtered=[o for o,e in zip(fitting,first_errors) if e<=threshold*3]
    counts={pid:sum(p==pid for _,p,_ in filtered) for pid in ids}
    filtered=[o for o in filtered if counts[o[1]]>=2]
    if any(sum(i==iid for i,_,_ in filtered)<(4 if images[iid].get('lens_mode','KNOWN')=='KNOWN' else 6) for iid in poses):
        raise ReconstructionError('Too many inconsistent markers in one or more images. Check marker matches before solving again.')
    if len(filtered)<len(fitting):
        optimized=optimize(optimized.x,filtered)
        poses,cloud=unpack(optimized.x)
    warnings=[]
    poses,cloud=unpack(optimized.x)
    if any(optimized.active_mask[j] for j in lens_indices.values()):
        raise ReconstructionError('An estimated lens reached its search limit. Add better views or provide a known lens.')
    if any(images[i].get('lens_mode','KNOWN')!='KNOWN' for i in images):
        warnings.append('Lenses estimated assuming centred images and no distortion. Crops or distortion can bias shape even with low fit error.')
    if not optimized.success:
        raise ReconstructionError('Refinement did not converge within the work limit. Check lens values, spread out markers, or simplify the image set.')
    # Reject unstable/behind-camera points after refinement and report every
    # observation, including excluded ones, so errors cannot disappear silently.
    accepted={}
    for pid,x in cloud.items():
        visible=[(i,xy) for i,p,xy in filtered if p==pid]
        if len(visible)>=2 and triangulate(visible,poses,images,min_angle) is not None:
            if all(project_point(x,poses[i],images[i])[1]>1e-6 for i,_ in visible):
                accepted[pid]=x
    cloud=accepted
    if len(cloud)<6:
        raise ReconstructionError('Fewer than 6 stable fitting markers remain. Add reliable matches at different depths.')
    used_pairs={(i,p) for i,p,_ in filtered if p in cloud}
    reports=[]
    for (i,p),xy in obs.items():
        if p in cloud:
            uv,z=project_point(cloud[p],poses[i],images[i])
            reports.append(dict(image_id=i,point_id=p,error_px=float(np.linalg.norm(uv-xy)),predicted=uv.tolist(),used=(i,p) in used_pairs,checkpoint=False))
    for iid in poses:
        rows=[r for r in reports if r['image_id']==iid and r['used']]
        minimum=4 if images[iid].get('lens_mode','KNOWN')=='KNOWN' else 6
        if len(rows)<minimum:
            raise ReconstructionError('Too few stable markers remain in '+images[iid]['name']+'. Add reliable matches.')
        if len(rows)<6:
            if max(r['error_px'] for r in rows)>min(threshold,3.):
                raise ReconstructionError('Sparse camera fit is inconsistent in '+images[iid]['name']+'. Add reliable matches.')
            warnings.append(images[iid]['name']+f': only {len(rows)} stable markers support this camera; check alignment carefully.')
    fitting_errors=[r['error_px'] for r in reports if r['used']]
    rms=math.sqrt(np.mean(np.square(fitting_errors)))
    if rms>threshold*2:
        raise ReconstructionError(f'Fit error remains high ({rms:.2f} pixels). Check focal lengths and mark placement.')
    if len(cloud)<len(fit):
        warnings.append(f'{len(fit)-len(cloud)} fitting markers could not be reconstructed reliably.')
    excluded=sum(not r['used'] for r in reports)
    if excluded:
        warnings.append(f'{excluded} inconsistent observations excluded; inspect the error report.')
    # A checkpoint uses exactly two solved views for triangulation and evaluates
    # the remaining observations. It never participates in bundle adjustment.
    for pid,p in points.items():
        if not p.get('checkpoint',False):
            continue
        visible=[(i,obs[i,pid]) for i in images if (i,pid) in obs]
        if len(visible)<3:
            warnings.append(f"Checkpoint {p['name']} needs at least 3 views for an independent check.")
            continue
        x=triangulate(visible[:2],poses,images,min_angle)
        if x is None:
            warnings.append(f"Checkpoint {p['name']} has insufficient depth information in its first two views.")
            continue
        cloud[pid]=x
        for iid,xy in visible[2:]:
            uv,z=project_point(x,poses[iid],images[iid])
            reports.append(dict(image_id=iid,point_id=pid,error_px=float(np.linalg.norm(uv-xy)),predicted=uv.tolist(),used=False,checkpoint=True))
    # Optional real-world scale and right-handed orientation using 3 features.
    scale=1.
    sc=project.get('scale',{})
    if sc.get('enabled'):
        a,b=sc.get('a'),sc.get('b')
        distance=float(sc.get('distance',0))
        if a not in cloud or b not in cloud or a==b or not math.isfinite(distance) or distance<=0:
            raise ReconstructionError('Scale needs two different reconstructed markers and a positive distance.')
        length=np.linalg.norm(cloud[a]-cloud[b])
        if length<1e-8:
            raise ReconstructionError('Scale markers are coincident.')
        scale=distance/length
    rotation=np.eye(3)
    origin=np.zeros(3)
    axes=project.get('axes',{})
    if axes.get('enabled'):
        names=[axes.get(k) for k in ('origin','x','plane')]
        if len(set(names))!=3 or any(p not in cloud for p in names):
            raise ReconstructionError('Orientation needs three different reconstructed markers: origin, +X, and +Y side of the floor plane.')
        origin=cloud[names[0]].copy()
        x=cloud[names[1]]-origin
        y=cloud[names[2]]-origin
        if np.linalg.norm(x)<1e-8 or np.linalg.norm(y)<1e-8:
            raise ReconstructionError('Orientation markers are coincident.')
        x/=np.linalg.norm(x)
        z=np.cross(x,y)
        if np.linalg.norm(z)<np.linalg.norm(y)*.01:
            raise ReconstructionError('Orientation markers are nearly collinear. Choose a wider triangle.')
        z/=np.linalg.norm(z)
        y=np.cross(z,x)
        rotation=np.stack((x,y,z))
    transformed={p:(scale*rotation@(x-origin)).tolist() for p,x in cloud.items()}
    cameras={}
    for iid,(r,t) in poses.items():
        center=-r.T@t
        cameras[iid]=dict(lens_mode=images[iid].get('lens_mode','KNOWN'),center=(scale*rotation@(center-origin)).tolist(),world_to_camera=(r@rotation.T).tolist(),focal_px=images[iid]['focal_px'],width=images[iid]['width'],height=images[iid]['height'])
    check=[r['error_px'] for r in reports if r['checkpoint']]
    if check and max(check)>threshold*3:
        warnings.append('Independent checkpoint error is high. Inspect matches and lens values before trusting dimensions.')
    tick('Reconstruction complete.')
    return dict(version=2,fingerprint=fingerprint(project),cameras=cameras,points=transformed,reports=reports,rms_px=rms,checkpoint_rms_px=math.sqrt(np.mean(np.square(check))) if check else None,warnings=warnings,metric=bool(sc.get('enabled')),anchor=anchor)


def _solve_calibration(project,cancel=None,progress=None):
    cv2.setRNGSeed(0)
    control=getattr(progress,'control',None)
    try:
        if control and 'global' in control.completed:
            raise ReconstructionError(control.initialization_error or 'Previous global initialization failed; continuing the remaining starting groups.')
        if control:control.begin('global')
        result=_solve_once(project,cancel,progress)
        result['initialization']='global'
        return result
    except (ReconstructionError,AttemptStalled) as exc:
        if control:
            if not control.initialization_error:control.initialization_error=str(exc)
            control.failed(exc)
        if cancel is not None and cancel.is_set():
            raise
        # Invalid input must never be made acceptable by an alternate initializer.
        validate(project)
        from .incremental import incremental_solve
        try:
            return incremental_solve(project,cancel,progress,exc)
        except (ReconstructionError,SearchPaused) as exc:
            partial=getattr(control,'best_partial',None)
            if partial is not None and not (cancel is not None and cancel.is_set()):
                import copy
                partial=copy.deepcopy(partial)
                if isinstance(exc,SearchPaused):
                    partial['search_resume']=dict(exc.resume,best_partial=copy.deepcopy(partial))
                    partial['search_stop']='time_limit'
                return partial
            raise


def solve(project,cancel=None,progress=None,*,time_limit=600,resume=None):
    from .solve_timing import run_timed
    return run_timed(lambda: _solve_dispatch(project,cancel,progress,time_limit=time_limit,resume=resume),resume)


def _solve_dispatch(project,cancel=None,progress=None,*,time_limit=600,resume=None):
    if project.get('solve_mode','CUSTOM')=='PROGRESSIVE':
        from .progressive import solve_progressive
        return solve_progressive(project,cancel,progress,time_limit,resume,_solve_single)
    return _solve_single(project,cancel,progress,time_limit=time_limit,resume=resume)


def _solve_single(project,cancel=None,progress=None,*,time_limit=600,resume=None):
    import copy
    from .orientation import calibration_fingerprint,geometry_fingerprint,apply
    if not math.isfinite(time_limit) or time_limit<=0:raise ValueError('Solve time budget must be positive and finite.')
    validate(project)
    control=SearchControl(time_limit,resume)
    if resume and resume.get('best_partial'):
        control.best_partial=copy.deepcopy(resume['best_partial'])
    def bounded_progress(message):
        if cancel is not None and cancel.is_set():raise ReconstructionError('Solve cancelled; previous result preserved.')
        control.check()
        if progress:progress(f'{int(control.clock()-control.started)}s / {int(time_limit)}s · Attempt {control.count}: '+message)
    bounded_progress.control=control
    payload=copy.deepcopy(project)
    modern=project.get('axes',{}).get('version')==2
    if modern:payload['axes']={'enabled':False}
    result=_solve_calibration(payload,cancel,bounded_progress)
    result['geometry_fingerprint']=geometry_fingerprint(project)
    result['calibration_fingerprint']=calibration_fingerprint(project)
    result['alignment_base']=copy.deepcopy({k:result[k] for k in ('points','cameras')})
    if modern:
        try:result=apply(result,project)
        except ValueError as exc:
            from .orientation import preserve_calibration
            result=preserve_calibration(result,project,exc)
    result['fingerprint']=fingerprint(project)
    return result
