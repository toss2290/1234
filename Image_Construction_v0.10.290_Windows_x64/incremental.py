"""Incremental camera calibration for partially overlapping images."""
import copy
import itertools
import math
import numpy as np
from .opencv_native import cv2
from scipy.optimize import least_squares


def incremental_solve(project,cancel,progress,original_error):
    from .solver import (validate,estimate_lenses,triangulate,project_point,
                         intrinsic,reference_size,_solve_once,ReconstructionError,fingerprint)
    from .solve_limits import AttemptStalled
    from .camera_registration import ranked_pending,sparse_pose
    control=getattr(progress,"control",None)
    images,points,obs,tolerance,min_angle=validate(project)
    fit=[p for p in points if not points[p].get('checkpoint')]
    def tick(message):
        if cancel is not None and cancel.is_set():raise ReconstructionError('Solve cancelled.')
        if progress:progress(message)
    candidates=[]
    for a,b in itertools.combinations(images,2):
        common=[p for p in fit if (a,p) in obs and (b,p) in obs]
        if len(common)>=8:candidates.append((len(common),a,b))
    failures=[]
    def retain_partial(result):
        if control is None:return
        previous=getattr(control,'best_partial',None)
        rank=lambda r:(len(r['cameras']),len(r['points']),-r['rms_px'])
        if previous is not None and rank(previous)>=rank(result):return
        # Seed solves have no project scale. Apply it only when both markers
        # were reconstructed; never silently substitute an arbitrary scale.
        candidate=copy.deepcopy(result)
        scale=project.get('scale',{})
        if scale.get('enabled'):
            a,b=scale.get('a'),scale.get('b')
            cloud=candidate['points']
            if a not in cloud or b not in cloud or a==b:return
            length=np.linalg.norm(np.asarray(cloud[a])-cloud[b])
            distance=float(scale.get('distance',0))
            if length<1e-8 or not np.isfinite(distance) or distance<=0:return
            factor=distance/length
            candidate['points']={p:(np.asarray(x)*factor).tolist() for p,x in cloud.items()}
            for camera in candidate['cameras'].values():camera['center']=(np.asarray(camera['center'])*factor).tolist()
            candidate['metric']=True
        # Legacy orientation is baked into the main solver; retain only results
        # whose frame can be applied by the modern post-calibration path.
        if project.get('axes',{}).get('enabled'):return
        candidate['fingerprint']=fingerprint(project)
        candidate['initialization']='incremental'
        control.best_partial=candidate
        control.checkpoint()
    def subset(ids,current):
        p=copy.deepcopy(project)
        p['images']=[dict(current[i]) for i in ids]
        p['observations']=[o for o in p['observations'] if o['image_id'] in ids]
        p['scale']={'enabled':False};p['axes']={'enabled':False}
        return p
    def unpack(result):
        poses={}
        for i,c in result['cameras'].items():
            r=np.array(c['world_to_camera']);poses[i]=(r,-r@np.array(c['center']))
        return poses,{p:np.array(x) for p,x in result['points'].items() if p in fit}
    starts=[]
    edges={(a,b):n for n,a,b in candidates}
    for group in itertools.combinations(images,3):
        links=[edges.get((a,b),0) for a,b in itertools.combinations(group,2)]
        if sum(v>0 for v in links)>=2:starts.append((sum(links),group))
    starts=[(group,None) for _,group in sorted(starts,reverse=True)[:12]]+[((a,b),None) for n,a,b in sorted(candidates,reverse=True)[:8]]
    starts.sort(key=lambda item:(min(edges.get(tuple(pair),0) for pair in itertools.combinations(item[0],2) if edges.get(tuple(pair),0))>=12, sum(edges.get(tuple(pair),0) for pair in itertools.combinations(item[0],2))),reverse=True)
    # A fundamental-matrix lens estimate is fragile with imprecise manual
    # clicks. Try perspective initializations too; every free lens is then
    # optimized, and additional views must independently agree with the cloud.
    if 'automatic lens initialization' in str(original_error):
        starts += [((a,b),ratio) for ratio in (1.4,.8,2.5,.5,4.) for n,a,b in sorted(candidates,reverse=True)[:8]]
    # Resume accepted geometry before rebuilding previously successful cameras.
    saved=copy.deepcopy(getattr(control,'best_partial',None)) if control else None
    if saved and set(saved['cameras']).issubset(images):
        ids=tuple(saved['cameras'])
        anchor=saved['anchor'];second=next((i for i in ids if i!=anchor),None)
        if second is not None:
            baseline=np.linalg.norm(np.array(saved['cameras'][second]['center'])-np.array(saved['cameras'][anchor]['center']))
            if baseline>1e-8:
                saved['points']={p:(np.array(x)/baseline).tolist() for p,x in saved['points'].items()}
                for c in saved['cameras'].values():c['center']=(np.array(c['center'])/baseline).tolist()
                saved['metric']=False
                starts.insert(0,(ids,'resume'))
    if control:
        starts.sort(key=lambda item:'seed:'+','.join(item[0])+':'+str(item[1]) in control.deferred)
    for group,ratio in starts:
        key='seed:'+','.join(group)+':'+str(ratio)
        if control and key in control.completed:continue
        if control:control.begin(key)
        tick('Trying starting images '+', '.join(images[i]['name'] for i in group)+'…')
        current=copy.deepcopy(images)
        try:
            seed=subset(group,current)
            if ratio not in (None,'resume'):
                for im in seed['images']:
                    if im.get('lens_mode')!='KNOWN':
                        im['lens_mode']='KNOWN';im['focal_px']=ratio*reference_size(im)
            partial=copy.deepcopy(saved) if ratio=='resume' else _solve_once(seed,cancel,progress)
            if ratio in (None,'resume'):retain_partial(partial)
            poses,cloud=unpack(partial)
            anchor=partial['anchor'];second=next(i for i in poses if i!=anchor)
            staged=bool(partial.get("staged_lens_fallback"))
            tier=6
            while len(poses)<len(images):
                for i,c in partial['cameras'].items():
                    current[i]['focal_px']=c['focal_px'];current[i]['initial_focal_px']=c['focal_px']
                options=[]
                for iid,shared in ranked_pending(current,poses,cloud,obs):
                    im=current[iid]
                    tick(f'Calibrating {im["name"]} from shared 3D markers…')
                    if len(shared)<tier:continue
                    xyz=np.array([cloud[p] for p in shared]);xy=np.array([obs[iid,p] for p in shared])
                    if len(shared)<6:
                        pose=sparse_pose(xyz,xy,im,tolerance)
                        if pose is not None:
                            errors=[np.linalg.norm(project_point(pt,pose,im)[0]-v) for pt,v in zip(xyz,xy)]
                            options.append((len(shared),-float(np.median(errors)),iid,pose,im['focal_px']))
                        continue
                    free=im.get('lens_mode','KNOWN')!='KNOWN' 
                    size=reference_size(im)
                    focals=[im['focal_px']] if not free else [size*v for v in (.25,.4,.6,.8,1.,1.4,2.,3.,4.,6.)]
                    for focal in focals:
                        trial=dict(im,focal_px=focal)
                        ok,rv,tv,idx=cv2.solvePnPRansac(xyz,xy,intrinsic(trial),None,iterationsCount=600,reprojectionError=tolerance*3,confidence=.999,flags=cv2.SOLVEPNP_EPNP)
                        if not ok or idx is None or len(idx)<6:continue
                        subset_indices=idx.ravel()
                        x0=np.r_[rv.ravel(),tv.ravel(),math.log(focal)] if free else np.r_[rv.ravel(),tv.ravel()]
                        def residual(x):
                            tick(f'Refining initial camera for {im["name"]}…')
                            r=cv2.Rodrigues(x[:3])[0];t=x[3:6]
                            q=xyz[subset_indices]@r.T+t
                            f=np.exp(x[6]) if free else focal
                            return (q[:,:2]/np.maximum(q[:,2:3],1e-8)*f+[(im['width']-1)/2,(im['height']-1)/2]-xy[subset_indices]).ravel()
                        lower=np.full(len(x0),-np.inf);upper=np.full(len(x0),np.inf)
                        if free:lower[-1]=math.log(.15*size);upper[-1]=math.log(8*size)
                        optimized=least_squares(residual,x0,bounds=(lower,upper),loss='soft_l1',f_scale=tolerance,max_nfev=150)
                        x=optimized.x;f=float(np.exp(x[6])) if free else focal
                        pose=(cv2.Rodrigues(x[:3])[0],x[3:6]);trial['focal_px']=f
                        errs=np.array([np.linalg.norm(project_point(pt,pose,trial)[0]-v) if project_point(pt,pose,trial)[1]>0 else 1e10 for pt,v in zip(xyz,xy)])
                        good=errs<=tolerance*3
                        if good.sum()>=6 and optimized.success:
                            options.append((int(good.sum()),-float(np.median(errs[good])),iid,pose,f))
                if not options:
                    if tier>4:
                        tier-=1
                        continue
                    raise ReconstructionError('Insufficient consistent shared markers to add the remaining images. Four/five-marker fallback requires a known lens.')
                tier=6
                registered=False
                seen=set()
                slow=False
                for option in sorted(options,key=lambda item:item[:2],reverse=True):
                    _,_,iid,pose,focal=option
                    if iid in seen:continue
                    seen.add(iid)
                    saved_poses=copy.deepcopy(poses);saved_cloud=copy.deepcopy(cloud);saved_current=copy.deepcopy(current)
                    if control:control.checkpoint()
                    try:
                        poses[iid]=pose;current[iid]['focal_px']=focal;current[iid]['initial_focal_px']=focal
                        # New locators are triangulated robustly: one misplaced observation
                        # must not prevent a feature seen well in other views from entering.
                        for pid in fit:
                            if pid in cloud:continue
                            visible=[(i,obs[i,pid]) for i in poses if (i,pid) in obs]
                            if len(visible)<2:continue
                            best=None
                            for pair in list(itertools.combinations(visible,2))[:30]:
                                x=triangulate(pair,poses,current,min_angle)
                                if x is None:continue
                                errors=[np.linalg.norm(project_point(x,poses[i],current[i])[0]-v) for i,v in visible]
                                good=[v for v,e in zip(visible,errors) if e<=tolerance*3]
                                if len(good)>=2 and (best is None or len(good)>best[0]):best=(len(good),x)
                            if best:cloud[pid]=best[1]
                        tick(f'Jointly refining {len(poses)}/{len(images)} cameras…')
                        from .staged_refinement import refine_addition
                        partial,staged=refine_addition(subset(list(poses),current),cancel,progress,
                            (poses,cloud,anchor,second),set(saved_poses),staged)
                        retain_partial(partial)
                        poses,cloud=unpack(partial)
                        registered=True
                        break
                    except (ReconstructionError,AttemptStalled) as exc:
                        if cancel is not None and cancel.is_set():raise
                        slow=slow or isinstance(exc,AttemptStalled)
                        poses=saved_poses;cloud=saved_cloud;current=saved_current
                if not registered:
                    if slow:raise AttemptStalled('Remaining camera refinements need a longer search slice.')
                    raise ReconstructionError('No remaining camera passed joint refinement with this starting group.')
            for i,c in partial['cameras'].items():
                current[i]['focal_px']=c['focal_px'];current[i]['initial_focal_px']=c['focal_px']
            final=copy.deepcopy(project);final['images']=[current[i] for i in images]
            if staged:
                from .staged_refinement import finish_staged
                result=finish_staged(final,cancel,progress,(poses,cloud,anchor,second))
            else:
                result=_solve_once(final,cancel,progress,initial=(poses,cloud,anchor,second))
            result['fingerprint']=fingerprint(project)
            result['initialization']='incremental'
            return result
        except (ReconstructionError,AttemptStalled) as exc:
            if cancel is not None and cancel.is_set():raise
            if control:control.failed(exc)
            tick('Starting pair rejected: '+str(exc))
            failures.append(str(exc))
    if control:control.finished_search()
    message=str(original_error)
    if 'automatic lens initialization' not in message:
        message+=' Incremental calibration also failed; add or correct shared markers, particularly between weakly connected views.'
    error=ReconstructionError(message)
    error.affected_images=getattr(original_error,'affected_images',[])
    raise error
