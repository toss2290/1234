"""Bounded perspective-guide extensions, shared by both editors."""
import math


def clip(a,b,bounds,infinite=False):
    low,high=(-math.inf,math.inf) if infinite else (0.,1.)
    delta=(b[0]-a[0],b[1]-a[1])
    if math.hypot(*delta)<1e-8:return None
    for start,d,minimum,maximum in zip(a,delta,bounds[:2],bounds[2:]):
        if abs(d)<1e-12:
            if not minimum<=start<=maximum:return None
        else:
            enter,leave=sorted(((minimum-start)/d,(maximum-start)/d))
            low=max(low,enter);high=min(high,leave)
    if low>=high:return None
    return [(a[0]+t*delta[0],a[1]+t*delta[1]) for t in (low,high)]


def extensions(points,bounds):
    """Yield segment indices and clipped lines from handles toward their common VP."""
    def cross(a,b):return a[0]*b[1]-a[1]*b[0]
    for base in range(0,len(points)-3,4):
        a,b,c,d=points[base:base+4]
        u=(b[0]-a[0],b[1]-a[1]);v=(d[0]-c[0],d[1]-c[1])
        scale=math.hypot(*u)*math.hypot(*v)
        if scale<1e-8:continue
        determinant=cross(u,v)
        if abs(determinant)<scale*1e-10:
            # Parallel guides have a VP at infinity, so continue to viewport bounds.
            for i in (base,base+2):
                segment=clip(points[i],points[i+1],bounds,infinite=True)
                if segment:yield i,segment
            continue
        t=cross((c[0]-a[0],c[1]-a[1]),v)/determinant
        meeting=(a[0]+t*u[0],a[1]+t*u[1])
        for i in (base,base+2):
            p,q=points[i:i+2];direction=(q[0]-p[0],q[1]-p[1])
            length2=direction[0]**2+direction[1]**2
            along=((meeting[0]-p[0])*direction[0]+(meeting[1]-p[1])*direction[1])/length2
            if 0<=along<=1:continue  # The solid guide already reaches the VP.
            near=p if along<0 else q
            segment=clip(near,meeting,bounds)
            if segment:yield i,segment
