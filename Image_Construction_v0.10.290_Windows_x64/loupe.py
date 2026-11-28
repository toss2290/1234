from .i18n import iface as _ir_iface
"""Transient, GPU-backed precision preview; never modifies source pixels."""
import bpy
import gpu
import blf
from gpu_extras.batch import batch_for_shader

def draw():
    from .workflow import key,_previews,canvas_bounds,active
    from .addon import state,selected
    c=bpy.context
    if not c.region or c.region.type!='WINDOW' or not active(c):return
    preview=_previews.get(key(c))
    s=state(c)
    if not preview or not s.drag_magnifier:return
    photo,point,mark=selected(s)
    if not mark or (photo.uid,point.uid)!=preview[0] or c.space_data.image!=photo.image:return
    size=160
    left,right=canvas_bounds(c.area,c.region)
    if right-left<size+8 or c.region.height<size+8:return
    x,y=preview[1]-c.region.x,preview[2]-c.region.y
    x=x+28 if x+28+size<right else x-28-size
    x=max(left+4,min(right-size-4,x));y=max(4,min(c.region.height-size-4,y-size/2))
    scale=max(4.0,c.space_data.zoom[0]*4)
    u=(mark.x+.5)/photo.width;v=1-(mark.y+.5)/photo.height
    du=size/(2*photo.width*scale);dv=size/(2*photo.height*scale)
    u0,u1=max(0,u-du),min(1,u+du);v0,v1=max(0,v-dv),min(1,v+dv)
    x0=x+size/2+(u0-u)*photo.width*scale;x1=x+size/2+(u1-u)*photo.width*scale
    y0=y+size/2+(v0-v)*photo.height*scale;y1=y+size/2+(v1-v)*photo.height*scale
    flat=gpu.shader.from_builtin('UNIFORM_COLOR')
    def shape(points,color,kind='TRI_FAN'):
        flat.bind();flat.uniform_float('color',color)
        batch_for_shader(flat,kind,{'pos':points}).draw(flat)
    blend=gpu.state.blend_get();line=gpu.state.line_width_get()
    try:
        gpu.state.blend_set('ALPHA')
        shape([(x-2,y-2),(x+size+2,y-2),(x+size+2,y+size+2),(x-2,y+size+2)],(.04,.04,.04,1))
        # Image textures are scene-linear; encode to display sRGB for this overlay.
        shader=gpu.shader.from_builtin('IMAGE_SCENE_LINEAR_TO_REC709_SRGB')
        shader.bind();shader.uniform_sampler('image',gpu.texture.from_image(photo.image))
        batch_for_shader(shader,'TRI_FAN',{'pos':[(x0,y0),(x1,y0),(x1,y1),(x0,y1)],'texCoord':[(u0,v0),(u1,v0),(u1,v1),(u0,v1)]}).draw(shader)
        cx,cy=x+size/2,y+size/2
        lines=[(cx-12,cy),(cx-3,cy),(cx+3,cy),(cx+12,cy),(cx,cy-12),(cx,cy-3),(cx,cy+3),(cx,cy+12)]
        gpu.state.line_width_set(3);shape(lines,(0,0,0,1),'LINES')
        gpu.state.line_width_set(1);shape(lines,(1,1,.2,1),'LINES')
        shape([(x,y),(x+size,y),(x+size,y+size),(x,y+size),(x,y)],(.9,.9,.9,1),'LINE_STRIP')
        blf.size(0,12);blf.position(0,x+6,y+6,0);blf.color(0,1,1,1,1);blf.draw(0,_ir_iface('Precision'))
    finally:
        gpu.state.line_width_set(line);gpu.state.blend_set(blend)
