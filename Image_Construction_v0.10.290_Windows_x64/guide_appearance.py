"""Shared screen-space guide appearance for the Image Editor and camera viewport."""
import math,bpy
from mathutils import Vector,Matrix
from gpu_extras.batch import batch_for_shader


def scale():return bpy.context.preferences.system.ui_scale or 1.0

def redraw(s,c):
    from .live_guides import redraw as refresh
    refresh()


def hit_radius(s):return max(8,s.guide_handle_size+9)*scale()


def line_vertices(a,b,width):
    a=Vector(a);b=Vector(b);d=b-a
    if d.length<1e-6:return []
    n=Vector((-d.y,d.x)).normalized()*width/2
    return [a+n,a-n,b-n,a+n,b-n,b+n]


def line(shader,a,b,color,s,extension=False):
    width=s.guide_line_width*scale()
    if extension:width=max(.5*scale(),width*.45)
    for thickness,tint in ((width+2*scale(),(0,0,0,.8)),(width,color)):
        if extension and tint[0:3]==(0,0,0):continue
        vertices=line_vertices(a,b,thickness)
        if vertices:
            shader.bind();shader.uniform_float('color',tint)
            batch_for_shader(shader,'TRIS',{'pos':vertices}).draw(shader)


def disk(shader,x,y,r,color,inner=0):
    points=[Vector((math.cos(i*math.tau/32),math.sin(i*math.tau/32))) for i in range(33)]
    center=Vector((x,y));vertices=[]
    for a,b in zip(points,points[1:]):
        if inner:vertices.extend((center+a*r,center+b*r,center+b*inner,center+a*r,center+b*inner,center+a*inner))
        else:vertices.extend((center,center+a*r,center+b*r))
    shader.bind();shader.uniform_float('color',color)
    batch_for_shader(shader,'TRIS',{'pos':vertices}).draw(shader)


def handle(shader,x,y,color,key,s):
    radius=s.guide_handle_size*scale();ring=key in {'O','R','P'} or s.guide_handle_type=='HOLLOW'
    disk(shader,x,y,radius+scale(),(0,0,0,.9),max(0,radius-2.2*scale()) if ring else 0)
    disk(shader,x,y,radius,color,max(0,radius-1.2*scale()) if ring else 0)
    return radius+3*scale()


def origin_segments(s,canvas):
    from . import origin_sync
    r=origin_sync.display_result(s)
    if not r:return []
    rotation=Matrix(r['world_to_camera']);q=-(rotation@Vector(r['center']))
    if q.z<=1e-8:return []
    w,h=r['width'],r['height'];f=r['focal_px'];cx,cy=r['principal']
    uv=((q.x/q.z*f+cx)/w,1-(q.y/q.z*f+cy)/h)
    origin=Vector(canvas.view_to_region(*uv,clip=False))
    zero=Vector(canvas.view_to_region(0,0,clip=False));one=Vector(canvas.view_to_region(1,1,clip=False));size=one-zero
    segments=[]
    for i,axis in enumerate('XYZ'):
        if axis==s.reference_axis[-1]:continue
        d=rotation.col[i]
        direction=Vector(((d.x*q.z-q.x*d.z)*size.x/w,-(d.y*q.z-q.y*d.z)*size.y/h))
        if direction.length<1e-8:continue
        end=origin+direction.normalized()*60*scale()
        segments.append((axis,origin,end))
    return segments


def draw_origin(shader,s,canvas):
    from . import perspective as pm
    from .addon import contrast_label
    for axis,a,b in origin_segments(s,canvas):
        color=pm.COLORS['XYZ'.index(axis)];line(shader,a,b,color,s)
        d=(b-a).normalized();side=Vector((-d.y,d.x));size=7*scale()
        line(shader,b,b-d*size+side*size*.45,color,s)
        line(shader,b,b-d*size-side*size*.45,color,s)
        contrast_label(b.x+3*scale(),b.y+3*scale(),color,axis)


def draw_panel(layout,s,compact=False):
    if compact:
        from .fine_tuning import disclosure
        box=disclosure(layout,s,'open_axes_appearance','Axes Guide Appearance')
    else:
        from .ui import section
        box=section(layout,s,'open_axes_appearance','Axes Guide Appearance')
    if box:
        box.prop(s,'guide_handle_type')
        box.prop(s,'guide_handle_size',slider=True)
        box.prop(s,'guide_line_width',slider=True)
        box.operator('image_construction.reset_axes_appearance',text='Reset Appearance',icon='LOOP_BACK')


class IC_OT_reset_axes_appearance(bpy.types.Operator):
    bl_idname='image_construction.reset_axes_appearance'
    bl_label='Reset Axes Guide Appearance'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,c):
        from .perspective import active
        return active(c)
    def execute(self,c):
        s=c.scene.image_construction_match
        s.guide_handle_type='SOLID';s.guide_handle_size=5;s.guide_line_width=1.5
        return {'FINISHED'}

