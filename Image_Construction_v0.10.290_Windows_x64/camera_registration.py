"""Strong-support-first registration and conservative low-support fallback."""
import numpy as np
from .opencv_native import cv2


def ranked_pending(images, poses, cloud, obs):
    rows=[(iid,[p for p in cloud if (iid,p) in obs]) for iid in images if iid not in poses]
    return sorted(rows,key=lambda row:len(row[1]),reverse=True)


def sparse_pose(xyz, xy, image, tolerance):
    """Return an unambiguous known-lens pose using ALL four/five matches."""
    from .solver import intrinsic,project_point
    if image.get('lens_mode','KNOWN')!='KNOWN' or len(xyz) not in (4,5):return None
    xyz=np.asarray(xyz,dtype=np.float64);xy=np.asarray(xy,dtype=np.float64)
    # Collinear or tightly clustered evidence cannot constrain a useful pose.
    singular=np.linalg.svd(xyz-xyz.mean(axis=0),compute_uv=False)
    if singular[0]<1e-8 or singular[1]<singular[0]*.01:return None
    spread=np.ptp(xy,axis=0)
    if spread[0]<image.get('content_width',image['width'])*.12 or spread[1]<image.get('content_height',image['height'])*.12:return None
    try:
        answer=cv2.solvePnPGeneric(xyz,xy,intrinsic(image),None,flags=cv2.SOLVEPNP_SQPNP)
    except cv2.error:return None
    candidates=[]
    for rv,tv in zip(answer[1],answer[2]):
        rv,tv=cv2.solvePnPRefineLM(xyz,xy,intrinsic(image),None,rv,tv)
        pose=(cv2.Rodrigues(rv)[0],tv.ravel())
        projected=[project_point(p,pose,image) for p in xyz]
        if any(z<=1e-6 or not np.isfinite(uv).all() for uv,z in projected):continue
        errors=np.linalg.norm(np.asarray([uv for uv,z in projected])-xy,axis=1)
        # Sparse cases have no spare observations for robust outlier rejection.
        if max(errors)>min(tolerance,3.):continue
        if not any(np.linalg.norm(pose[0]-p[1][0])<1e-4 and np.linalg.norm(pose[1]-p[1][1])<1e-4 for p in candidates):
            candidates.append((float(np.sqrt(np.mean(errors**2))),pose))
    candidates.sort(key=lambda row:row[0])
    if not candidates:return None
    if len(candidates)>1 and candidates[1][0]<=candidates[0][0]+.5:return None
    return candidates[0][1]
