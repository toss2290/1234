"""Independent two-vanishing-point calibration. No Blender dependencies.
Image coordinates are normalized, with v increasing upwards.
Extrinsics use camera X right, Y down, Z forward.
"""
import numpy as np
import math


def solve(data):
    w,h=data['size']
    if min(w,h)<2:raise ValueError('Load an image first.')
    def pixel(p):return np.array([p[0]*w,(1-p[1])*h,1.0])
    mode=str(data.get('vanishing_mode','2'))
    guides=np.asarray(data['guides'],float).reshape(8,2)
    c=pixel(data['principal'])[:2]
    def vanishing(points):
        p=[pixel(x) for x in points]
        if any(np.linalg.norm(p[i][:2]-p[i+1][:2])<8 for i in (0,2)):
            raise ValueError('Each guide must be at least 8 pixels long.')
        lines=[np.cross(p[i],p[i+1]) for i in (0,2)]
        lines=[line/np.linalg.norm(line[:2]) for line in lines]
        v=np.cross(*lines)
        if np.linalg.norm(v)<1e-7:raise ValueError('Use two distinct parallel edges for each direction, not the same line twice.')
        return v/np.linalg.norm(v)
    a=vanishing(guides[:4])
    b=vanishing(guides[4:]) if mode!='1' else None
    third=vanishing(np.asarray(data['guides_c']).reshape(4,2)) if mode=='3' else None
    if mode=='3' and data['lens_mode']=='AUTO':
        # Orthogonality of three vanishing directions gives cx, cy, cx²+cy²+f².
        # Normalize coordinates to image width to avoid a poorly scaled system.
        vs=[v/np.array([w,w,1.0]) for v in (a,b,third)]
        rows=[];rhs=[]
        for i,j in ((0,1),(0,2),(1,2)):
            u,v=vs[i],vs[j]
            rows.append([-u[0]*v[2]-v[0]*u[2],-u[1]*v[2]-v[1]*u[2],u[2]*v[2]])
            rhs.append(-float(u[:2]@v[:2]))
        if np.linalg.cond(rows)>1e8:raise ValueError('Three-point guides are degenerate. Use clearer convergence, or Known Lens.')
        cx,cy,q=np.linalg.solve(rows,rhs)
        c=np.array([cx,cy])*w
        f2=(q-cx*cx-cy*cy)*w*w
        if f2<=0:raise ValueError('The three guide pairs do not form a valid perpendicular camera setup.')
        f=math.sqrt(f2)
    elif mode=='1':
        if data['lens_mode']!='FIXED':raise ValueError('One-point perspective requires a known focal length.')
        f=float(data['lens'])*w/36.0
    aa=a[:2]-c*a[2];bb=b[:2]-c*b[2] if b is not None else None
    if mode=='2' and data['lens_mode']=='AUTO':
        denominator=a[2]*b[2]
        if abs(denominator)<1e-12:
            raise ValueError('These guides cannot determine focal length. Use Known Lens, or an image with two converging directions.')
        f2=-float(aa@bb)/denominator
        if f2<=0:raise ValueError('The guide pairs do not describe perpendicular directions at this principal point. Check the guides or image crop.')
        f=math.sqrt(f2)
    elif data['lens_mode']=='FIXED':f=float(data['lens'])*w/36.0
    if not .5<f*36/w<2000:raise ValueError('The inferred lens is extreme. Use longer, more clearly converging guides.')
    axis_a,axis_b=data['axes']
    if axis_a==axis_b:raise ValueError('Choose different axes for the two guide directions.')
    def direction(v,sign):
        ray=np.array([(v[0]-c[0]*v[2])/f,(v[1]-c[1]*v[2])/f,v[2]])
        if ray[2]<-1e-10 or abs(ray[2])<=1e-10 and ray[np.argmax(np.abs(ray))]<0:ray=-ray
        return ray/np.linalg.norm(ray)*sign
    da=direction(a,data['signs'][0])
    if mode=='1':
        # Axis B is aligned with screen-up at zero roll, projected onto A's normal plane.
        up=np.array([0.,-1.,0.]);db=up-da*(up@da)
        if np.linalg.norm(db)<1e-6:raise ValueError('Vanishing direction is too close to screen-up; choose another axis.')
        db/=np.linalg.norm(db)
        angle=float(data.get('roll',0))
        db=(db*math.cos(angle)+np.cross(da,db)*math.sin(angle))*data['signs'][1]
    else:db=direction(b,data['signs'][1])
    mismatch=abs(90-math.degrees(math.acos(np.clip(da@db,-1,1))))
    if mismatch>5:raise ValueError('Known lens and guide directions disagree by more than 5 degrees. Adjust the lens or guides.')
    # Closest orthonormal pair treats both directions equally when lens is fixed.
    u,_,vt=np.linalg.svd(np.column_stack((da,db)),full_matrices=False)
    pair=u@vt;R=np.zeros((3,3));R[:,axis_a]=pair[:,0];R[:,axis_b]=pair[:,1]
    remaining=next(i for i in range(3) if i not in (axis_a,axis_b))
    R[:,remaining]=np.cross(R[:,axis_a],R[:,axis_b])
    if np.linalg.det(R)<0:R[:,remaining]*=-1
    if mode=='3':
        dc=direction(third,data.get('sign_c',1))
        if max(abs(dc@da),abs(dc@db))>math.sin(math.radians(5)):
            raise ValueError('The third guide direction disagrees with the other axes. Check guides and lens.')
        measured=np.zeros((3,3));measured[:,axis_a]=da;measured[:,axis_b]=db;measured[:,remaining]=dc
        if np.linalg.det(measured)<=0:raise ValueError('Axis directions are mirrored. Reverse one signed axis to form a consistent XYZ frame.')
        u,_,vt=np.linalg.svd(measured);R=u@vt
    origin=pixel(data['origin']);ray=np.array([(origin[0]-c[0])/f,(origin[1]-c[1])/f,1.0])
    depth=float(data['depth'])
    reference=data.get('reference')
    if reference is not None:
        endpoint=pixel(reference['end'])
        if np.linalg.norm(endpoint[:2]-origin[:2])<12:
            raise ValueError('Place R farther from O; the reference must span at least 12 pixels.')
        length=float(reference['length'])
        if not math.isfinite(length) or length<=0:
            raise ValueError('Reference length must be positive.')
        endpoint_ray=np.array([(endpoint[0]-c[0])/f,(endpoint[1]-c[1])/f,1.0])
        displacement=R[:,int(reference['axis'])]*float(reference['sign'])*length
        # Both endpoints are shared world points: O=0 and R=signed axis*length.
        system=np.column_stack((endpoint_ray,-ray))
        distances,_,rank,singular=np.linalg.lstsq(system,displacement,rcond=None)
        if rank<2 or singular[-1]/singular[0]<1e-5:
            raise ValueError('Reference is too foreshortened. Use a clearer view or another axis.')
        endpoint_depth,depth=distances
        if min(depth,endpoint_depth)<=1e-6:
            raise ValueError('O to R opposes the reference direction. Check the reference axis and positive guide arrows.')
        predicted=ray*depth+displacement
        error=np.linalg.norm(predicted[:2]/predicted[2]*f+c-endpoint[:2])
        if not math.isfinite(error) or error>5:
            raise ValueError('O to R does not follow the reference axis. Check endpoints, guide directions and lens.')
    if depth<=0:raise ValueError('Camera depth must be positive.')
    center=-R.T@(ray*depth)
    return dict(width=w,height=h,focal_px=f,lens_mm=f*36/w,principal=c.tolist(),world_to_camera=R.tolist(),center=center.tolist(),axis_error=mismatch)


def project(result,point):
    q=np.asarray(result['world_to_camera'])@(np.asarray(point)-result['center'])
    if q[2]<=1e-8:return None
    pixel=q[:2]/q[2]*result['focal_px']+result['principal']
    return (float(pixel[0]/result['width']),float(1-pixel[1]/result['height']))


def lens_sensitivity(data):
    """One-pixel endpoint perturbation diagnostic, not a confidence interval."""
    if data['lens_mode']!='AUTO':return None
    base=dict(data)
    nominal=solve(base)['lens_mm'];values=[nominal];invalid=0
    for index in range(24 if data.get('vanishing_mode')=='3' else 16):
        for sign in (-1,1):
            field='guides_c' if index>=16 else 'guides';local=index-16 if index>=16 else index
            perturbed=dict(base);guides=list(data[field])
            guides[local]+=sign/data['size'][index%2];perturbed[field]=guides
            try:values.append(solve(perturbed)['lens_mm'])
            except ValueError:invalid+=1
    low,high=min(values),max(values)
    return dict(unstable=bool(invalid or max(abs(low-nominal),abs(high-nominal))/nominal>.1),low_mm=low,high_mm=high,invalid=invalid,pixels=1)
