"""Optional image filmstrip: transient view state, shared project selection."""
from .i18n import iface as _ir_iface
import bpy
import blf
import gpu
import math
from bpy.props import IntProperty
from gpu_extras.batch import batch_for_shader
from bpy.app.handlers import persistent

_views={}
_handler=None
_keymaps=[]
_live={}
_ghosts={}
_ghost_shader=None

class MatchStrip:
    """Use the existing filmstrip layout settings with P.Match image views."""
    is_pmatch=True
    def __init__(self,scene):object.__setattr__(self,'scene',scene)
    @property
    def images(self):return self.scene.ic_match_views
    @property
    def image_index(self):return self.scene.ic_match_index
    @property
    def solution(self):return ''
    def __getattr__(self,name):return getattr(self.scene.image_reconstruction,name)
    def __setattr__(self,name,value):
        if name=='image_index':self.scene.ic_match_index=value
        elif name!='solution':setattr(self.scene.image_reconstruction,name,value)

def settings(scene):
    from .projects import mode
    if mode(scene)=='PERSPECTIVE':
        return MatchStrip(scene)
    return scene.image_reconstruction

def canvas_poll(context):
    from .workflow import canvas_poll as reconstruction_canvas
    from .perspective import canvas
    return reconstruction_canvas(context) or canvas(context)

@persistent
def clear(*args):
    global _ghost_shader
    _ghost_shader=None
    _views.clear()
    _live.clear()
    _ghosts.clear()

def storage(s):
    return 'thumbnail_vertical' if s.thumbnail_orientation=='VERTICAL' else 'thumbnail_horizontal'

def clamp(value,low,high):return max(low,min(high,value))

def snapped_indices(extents,first,requested,maximum,base,gap):
    """Include a whole card once the requested edge passes half its image."""
    indices=[];used=base
    for i in range(first,len(extents)):
        full=used+extents[i]+gap
        if full>maximum+.001:break
        if indices and requested<used+gap+extents[i]*.5:break
        indices.append(i);used=full
    return indices,used

def layout(context):
    from .workflow import canvas_bounds
    if not getattr(context,'window',None) or not canvas_poll(context):return None
    s=settings(context.scene)
    if not s.show_thumbnails or not s.images or getattr(s,'is_pmatch',False) and len(s.images)<2:return None
    region=context.region
    left,right=canvas_bounds(context.area,region)
    scale=context.preferences.system.ui_scale
    gap=8*scale;nav=36*scale;grip=22*scale
    bottom=gap;top=region.height-gap
    # Respect a bottom header when region overlap is enabled.
    for r in context.area.regions:
        if r.type in {'HEADER','TOOL_HEADER'} and r.y<=region.y+1:
            bottom=max(bottom,r.y+r.height-region.y+gap)
        elif r.type in {'HEADER','TOOL_HEADER'} and r.height>1 and r.y>region.y+region.height/2:
            top=min(top,r.y-region.y-gap)
    left+=gap;right-=gap
    aw,ah=right-left,top-bottom
    if aw<170*scale or ah<180*scale:return None
    vertical=s.thumbnail_orientation=='VERTICAL'
    px,py,length,size=getattr(s,storage(s))
    size=clamp(size*scale,70*scale,min(420*scale,aw-2*gap-(0 if vertical else 2*nav),(ah-grip-2*nav-2*gap)/.62))
    ratios=[]
    for item in s.images:
        im=item.image
        iw,ih=im.size if im else (getattr(item,'width',1),getattr(item,'height',1))
        ratios.append(iw/ih if iw>0 and ih>0 else 1.6)
    border=4*scale
    # Horizontal shares height; vertical shares width. Inner image ratios stay exact.
    if vertical:
        cw=min(size,(ah-grip-2*nav-2*gap-border)*min(ratios)+border)
        widths=[cw]*len(ratios)
        heights=[(cw-border)/ratio+border for ratio in ratios]
        width=cw+2*gap;maximum=ah;base=grip+2*nav+gap
        extents=heights
    else:
        ch=min(size*.62,(aw-2*gap-2*nav-border)/max(ratios)+border)
        widths=[(ch-border)*ratio+border for ratio in ratios]
        heights=[ch]*len(ratios)
        height=ch+grip+2*gap;maximum=aw;base=2*nav+gap
        extents=widths
    key=(context.area.as_pointer(),context.scene.as_pointer(),vertical)
    selected=min(s.image_index,len(s.images)-1)
    signature=(tuple(i.uid for i in s.images),selected,length,maximum,tuple(extents))
    view=_views.setdefault(key,{'start':0,'signature':None})
    start=max(0,min(view['start'],len(s.images)-1))
    def visible(first):
        return snapped_indices(extents,first,length*scale,maximum,base,gap)[0]
    if view['signature'] and view['signature'][1]!=selected:view['end']=False
    if view['signature']!=signature and not view.get('end',False):
        if selected<start:start=selected
        while selected not in visible(start) and start<selected:start+=1
    view.update(start=start,signature=signature)
    indices=visible(start)
    # At the end of the list, expansion must reveal earlier images. There are
    # no later images to append, even though the strip has room to grow.
    if view.get('end',False) or start>0 and indices and indices[-1]==len(s.images)-1:
        backwards,_=snapped_indices(list(reversed(extents)),0,length*scale,maximum,base,gap)
        indices=[len(s.images)-1-i for i in reversed(backwards)]
        if indices:
            start=indices[0];view.update(start=start,end=True)
    count=len(indices)
    if not indices:return None
    fitted=base+sum(extents[i]+gap for i in indices)
    live=_live.get(key)
    overflow=0
    if live:
        requested=clamp(length*scale,base+min(extents)+gap,maximum)
        order=list(range(len(extents)-1,-1,-1)) if live['end'] else list(range(live['start'],len(extents)))
        indices=[];used=base
        for i in order:
            if indices and used>=requested:break
            indices.append(i);used+=extents[i]+gap
        if live['end']:indices.reverse()
        overflow=max(0,used-requested) if live['end'] else 0
        fitted=requested;count=len(indices)
    if vertical:height=fitted
    else:width=fitted
    x=left+clamp(px,0,1)*max(0,aw-width);y=bottom+clamp(py,0,1)*max(0,ah-height)
    if vertical:
        cards=[];offset=y+height-grip-nav-gap+overflow
        for i in indices:
            offset-=heights[i];cards.append((i,(x+gap,offset,widths[i],heights[i])));offset-=gap
        prev=(x,y+height-grip-nav,width,nav);nxt=(x,y,width,nav)
        edge=(x,y,width,6*scale)
    else:
        cards=[];offset=x+nav+gap-overflow
        for i in indices:
            cards.append((i,(offset,y+gap,widths[i],ch)));offset+=widths[i]+gap
        prev=(x,y,nav,height-grip);nxt=(x+width-nav,y,nav,height-grip)
        edge=(x+width-6*scale,y,6*scale,height-grip)
    corners={name:(cx-6*scale,cy-6*scale,12*scale,12*scale) for name,cx,cy in [('bl',x,y),('br',x+width,y),('tl',x,y+height),('tr',x+width,y+height)]}
    edges={'bottom':(x,y,width,6*scale),'top':(x,y+height-6*scale,width,6*scale)} if vertical else {'left':(x,y,6*scale,height),'right':(x+width-6*scale,y,6*scale,height)}
    if not vertical:edges['top']=(x,y+height-6*scale,width,6*scale)
    else:
        edges['left']=(x,y,6*scale,height)
        edges['right']=(x+width-6*scale,y,6*scale,height)
    return dict(rect=(x,y,width,height),cards=cards,view=view,count=count,nav=nav,scale=scale,corners=corners,edges=edges,
                key=key,clip=(x+gap,y+nav+gap,width-2*gap,height-grip-2*nav-2*gap) if vertical else (x+nav+gap,y+gap,width-2*nav-2*gap,height-grip-2*gap),
                vertical=vertical,prev=prev,next=nxt,edge=edge,
                grip=(x,y+height-grip,width,grip),corner=corners['tr'],
                bounds=(left,bottom,aw,ah),size=size)

def contains(rect,x,y):
    a,b,w,h=rect
    return a<=x<=a+w and b<=y<=b+h

def hit(context,x,y):
    data=layout(context)
    if not data:return None
    bx,by,bw,bh=data['rect'];pad=6*data['scale']
    return data if contains((bx-pad,by-pad,bw+2*pad,bh+2*pad),x-context.region.x,y-context.region.y) else None

def handle(data,x,y):
    for name,rect in data['corners'].items():
        if contains(rect,x,y):return 'corner_'+name
    for name,rect in data['edges'].items():
        if contains(rect,x,y):return 'edge_'+name
    return 'grip' if contains(data['grip'],x,y) else None

def scroll(context,data,step):
    s=settings(context.scene)
    data['view']['start']=max(0,min(len(s.images)-data['count'],data['view']['start']+step))
    data['view']['end']=False
    context.area.tag_redraw()

def click(context,event):
    data=hit(context,event.mouse_x,event.mouse_y)
    if not data:return False
    x=event.mouse_x-context.region.x;y=event.mouse_y-context.region.y
    if handle(data,x,y):
        bpy.ops.image_reconstruction.thumbnail_transform('INVOKE_DEFAULT',start_x=event.mouse_x,start_y=event.mouse_y)
        return True
    for index,rect in data['cards']:
        if contains(rect,x,y):
            s=settings(context.scene)
            s.image_index=index
            context.area.tag_redraw()
            if bpy.ops.image_reconstruction.reorder.poll():bpy.ops.image_reconstruction.reorder('INVOKE_DEFAULT',kind='images',uid=s.images[index].uid,thumbnails=True,start_x=event.mouse_x,start_y=event.mouse_y)
            return True
    if contains(data['prev'],x,y):scroll(context,data,-1)
    elif contains(data['next'],x,y):scroll(context,data,1)
    return True

def rounded(bounds,radius):
    x,y,w,h=bounds;r=min(radius,w/2,h/2)
    return [(cx+r*math.cos(a+i*math.pi/16),cy+r*math.sin(a+i*math.pi/16))
            for cx,cy,a in ((x+w-r,y+r,-math.pi/2),(x+w-r,y+h-r,0),(x+r,y+h-r,math.pi/2),(x+r,y+r,math.pi)) for i in range(9)]

def clipped(vertices,bounds):
    if bounds is None:return vertices
    x,y,w,h=bounds
    for axis,edge,sign in ((0,x,1),(0,x+w,-1),(1,y,1),(1,y+h,-1)):
        output=[]
        if not vertices:return []
        previous=vertices[-1];pin=sign*(previous[axis]-edge)>=0
        for point in vertices:
            inside=sign*(point[axis]-edge)>=0
            if inside!=pin:
                t=(edge-previous[axis])/(point[axis]-previous[axis])
                output.append(tuple(previous[j]+t*(point[j]-previous[j]) for j in (0,1)))
            if inside:output.append(point)
            previous=point;pin=inside
        vertices=output
    return vertices

def ghost_key(context):return (context.area.as_pointer(),context.scene.as_pointer())


def draw_ghost(context,data):
    global _ghost_shader
    ghost=_ghosts.get(ghost_key(context))
    if not ghost:return
    item=next((i for i in settings(context.scene).images if i.uid==ghost['uid']),None)
    if not item or not item.image:return
    x,y,w,h=ghost['rect'];scale=data['scale']
    flat=gpu.shader.from_builtin('UNIFORM_COLOR')
    flat.bind();flat.uniform_float('color',(0,0,0,.16))
    batch_for_shader(flat,'TRI_FAN',{'pos':rounded((x+4*scale,y-5*scale,w,h),8*scale)}).draw(flat)
    outer=rounded((x,y,w,h),8*scale)
    inner=rounded((x+2*scale,y+2*scale,w-4*scale,h-4*scale),6*scale)
    vertices=outer+inner;n=len(outer)
    triangles=[tri for i in range(n) for tri in ((i,(i+1)%n,n+i),((i+1)%n,n+(i+1)%n,n+i))]
    flat.uniform_float('color',(.12,.48,1,.8))
    batch_for_shader(flat,'TRIS',{'pos':vertices},indices=triangles).draw(flat)
    if _ghost_shader is None:
        interface=gpu.types.GPUStageInterfaceInfo('ir_ghost_uv')
        interface.smooth('VEC2','uv')
        info=gpu.types.GPUShaderCreateInfo()
        info.push_constant('MAT4','ModelViewProjectionMatrix')
        info.vertex_in(0,'VEC2','pos');info.vertex_in(1,'VEC2','texCoord')
        info.vertex_out(interface);info.sampler(0,'FLOAT_2D','image')
        info.fragment_out(0,'VEC4','fragColor')
        info.vertex_source('void main(){uv=texCoord;gl_Position=ModelViewProjectionMatrix*vec4(pos,0.0,1.0);}')
        info.fragment_source("""void main(){
            vec4 c=texture(image,uv);
            vec3 rgb=max(c.rgb,vec3(0.0));
            rgb=mix(1.055*pow(rgb,vec3(1.0/2.4))-0.055,12.92*rgb,lessThanEqual(rgb,vec3(0.0031308)));
            fragColor=vec4(rgb,c.a*0.72);
        }""")
        _ghost_shader=gpu.shader.create_from_info(info)
    border=2*scale;ix=x+border;iy=y+border;iw=w-2*border;ih=h-2*border
    vertices=rounded((ix,iy,iw,ih),6*scale)
    shader=_ghost_shader;shader.bind();shader.uniform_sampler('image',gpu.texture.from_image(item.image))
    batch_for_shader(shader,'TRI_FAN',{'pos':vertices,'texCoord':[((vx-ix)/iw,(vy-iy)/ih) for vx,vy in vertices]}).draw(shader)


def draw():
    c=bpy.context
    data=layout(c)
    if not data:return
    s=settings(c.scene)
    from .quality import diagnostics,COLORS
    photo_quality={} if getattr(s,'is_pmatch',False) else diagnostics(s)['photos']
    flat=gpu.shader.from_builtin('UNIFORM_COLOR')
    clip=None
    def rect(bounds,color):
        x,y,w,h=bounds
        flat.bind();flat.uniform_float('color',color)
        vertices=clipped(rounded(bounds,8*data['scale']),clip)
        if len(vertices)>=3:batch_for_shader(flat,'TRI_FAN',{'pos':vertices}).draw(flat)
    def label(text,x,y,width):
        blf.size(0,11*data['scale'])
        while text and blf.dimensions(0,text)[0]>width:text=text[:-2]+'…' if len(text)>2 else ''
        blf.color(0,0,0,0,1)
        for dx,dy in ((-1,-1),(1,-1),(-1,1),(1,1),(1,-2)):
            blf.position(0,x+dx,y+dy,0);blf.draw(0,text)
        blf.position(0,x,y,0);blf.color(0,1,1,1,1);blf.draw(0,text)
    blend=gpu.state.blend_get()
    try:
        gpu.state.blend_set('ALPHA')
        rect(data['rect'],(.025,.025,.025,.94))
        gx,gy,gw,gh=data['grip']
        label('⋮⋮  '+_ir_iface('Images'),gx+6*data['scale'],gy+6*data['scale'],gw-24*data['scale'])
        clip=data['clip'];cx,cy,cw,ch=clip
        blf.clipping(0,cx,cy,cx+cw,cy+ch);blf.enable(0,blf.CLIPPING)
        for index,bounds in data['cards']:
            item=s.images[index];x,y,w,h=bounds
            border=2*data['scale']
            rect(bounds,(.12,.48,1,1) if index==s.image_index else (.22,.22,.22,1))
            rect((x+border,y+border,w-2*border,h-2*border),(.065,.065,.065,1))
            pad=5*data['scale'];caption=18*data['scale']
            try:
                im=item.image
                if im and im.size[0] and im.size[1]:
                    ix,iy=x+border,y+border;iw,ih=w-2*border,h-2*border
                    vertices=clipped(rounded((ix,iy,iw,ih),6*data['scale']),clip)
                    shader=gpu.shader.from_builtin('IMAGE_SCENE_LINEAR_TO_REC709_SRGB')
                    shader.bind();shader.uniform_sampler('image',gpu.texture.from_image(im))
                    if len(vertices)>=3:batch_for_shader(shader,'TRI_FAN',{'pos':vertices,'texCoord':[((vx-ix)/iw,(vy-iy)/ih) for vx,vy in vertices]}).draw(shader)
                else:label('Unavailable',x+pad,y+h/2,w-2*pad)
            except (RuntimeError,ReferenceError,ValueError):
                label('Unavailable',x+pad,y+h/2,w-2*pad)
            label(f'{index+1}. {item.name}',x+pad,y+pad,w-2*pad)
            status=('GOOD' if item.camera else 'UNKNOWN') if getattr(s,'is_pmatch',False) else (photo_quality.get(item.uid,('UNKNOWN',None))[0] if item.enabled else 'UNKNOWN')
            # Match the image-list badge, with a dark rim for bright photos.
            diameter=12*data['scale'];rim=2*data['scale']
            bx=x+w-pad-diameter;by=y+h-pad-diameter
            rect((bx-rim,by-rim,diameter+2*rim,diameter+2*rim),(.025,.025,.025,.9))
            rect((bx,by,diameter,diameter),((.25,.8,.35,1) if item.camera else (.4,.4,.4,1)) if getattr(s,'is_pmatch',False) else COLORS[status])
        clip=None;blf.disable(0,blf.CLIPPING)
        for bounds,direction in ((data['prev'],-1),(data['next'],1)):
            x,y,w,h=bounds
            scale=data['scale'];bw,bh=(30,22) if data['vertical'] else (22,30)
            bw*=scale;bh*=scale;bx=x+(w-bw)/2;by=y+(h-bh)/2
            flat.bind();flat.uniform_float('color',(.23,.27,.28,1))
            batch_for_shader(flat,'TRI_FAN',{'pos':rounded((bx,by,bw,bh),5*scale)}).draw(flat)
            flat.uniform_float('color',(.055,.07,.075,1))
            batch_for_shader(flat,'TRI_FAN',{'pos':rounded((bx+scale,by+scale,bw-2*scale,bh-2*scale),4*scale)}).draw(flat)
            # Stemmed arrow, with generous breathing room inside the border.
            cx,cy=x+w/2,y+h/2
            # Triangulate the concave arrow explicitly instead of a triangle fan.
            vertices=[(-4,-.75),(1,-.75),(1,.75),(-4,.75),(-1,-3.8),(2.8,0),(-1,3.8),(-2,2.8),(.8,0),(-2,-2.8)]
            positions=[(cx+(vy if data['vertical'] else vx*direction)*scale,cy+(-vx*direction if data['vertical'] else vy)*scale) for vx,vy in vertices]
            flat.uniform_float('color',(.70,.76,.77,1))
            batch_for_shader(flat,'TRIS',{'pos':positions},indices=[(0,1,2),(0,2,3),(4,5,8),(4,8,9),(5,6,7),(5,7,8)]).draw(flat)
        draw_ghost(c,data)
    finally:
        blf.disable(0,blf.CLIPPING);gpu.state.blend_set(blend)

class IR_OT_thumbnail_transform(bpy.types.Operator):
    bl_idname='image_reconstruction.thumbnail_transform'
    bl_label='Move / Resize Image Thumbnails'
    bl_description='Drag the header to move, a long edge to extend, or any corner to enlarge; Escape cancels'
    bl_options={'UNDO','BLOCKING'}
    start_x:IntProperty(options={'HIDDEN','SKIP_SAVE'})
    start_y:IntProperty(options={'HIDDEN','SKIP_SAVE'})
    def invoke(self,context,event):
        mx=self.start_x if self.properties.is_property_set('start_x') else event.mouse_x
        my=self.start_y if self.properties.is_property_set('start_y') else event.mouse_y
        data=hit(context,mx,my)
        if not data:return {'CANCELLED'}
        x=mx-context.region.x;y=my-context.region.y
        self.action=handle(data,x,y)
        if not self.action:return {'CANCELLED'}
        self.scene=context.scene;self.area=context.area
        self.prop=storage(settings(self.scene))
        self.before=tuple(getattr(settings(self.scene),self.prop))
        self.custom_before=getattr(settings(self.scene),self.prop+'_custom')
        self.data=data;self.mouse=(mx,my)
        self.view_before=dict(data['view'])
        if self.action!='grip':_live[data['key']]={'start':data['view']['start'],'end':data['view'].get('end',False)}
        context.window_manager.modal_handler_add(self)
        from . import interaction_hints
        interaction_hints.drag(context,'Move / Resize Thumbnails | Release LMB: Confirm | Esc / RMB: Cancel')
        self.area.header_text_set(_ir_iface('Move / Resize Thumbnails • Esc or Right-Click: Cancel'))
        return {'RUNNING_MODAL'}
    def finish(self,c,cancel=False):
        from . import interaction_hints
        interaction_hints.finish(c)
        _live.pop(self.data['key'],None)
        try:
            if cancel:
                self.data['view'].clear();self.data['view'].update(self.view_before)
                setattr(settings(self.scene),self.prop,self.before)
                setattr(settings(self.scene),self.prop+'_custom',self.custom_before)
            c.window.cursor_set('DEFAULT')
            self.area.header_text_set(None);self.area.tag_redraw()
        except ReferenceError:pass
        return {'CANCELLED'} if cancel else {'FINISHED'}
    def modal(self,c,event):
        if not canvas_poll(c) or c.scene!=self.scene or c.area!=self.area:return self.finish(c,True)
        s=settings(self.scene)
        if not s.show_thumbnails or storage(s)!=self.prop:return self.finish(c,True)
        if event.type in {'ESC','RIGHTMOUSE'} and event.value=='PRESS':return self.finish(c,True)
        if event.type=='MOUSEMOVE' or (event.type=='LEFTMOUSE' and event.value=='RELEASE'):
            if event.type=='LEFTMOUSE':
                _live.pop(self.data['key'],None)
                self.data['view'].clear();self.data['view'].update(self.view_before)
            dx=event.mouse_x-self.mouse[0];dy=event.mouse_y-self.mouse[1]
            d=self.data;x,y,w,h=d['rect'];left,bottom,aw,ah=d['bounds'];scale=d['scale']
            px,py,length,size=self.before
            if self.action=='grip':
                x+=dx;y+=dy
            else:
                length=(h if d['vertical'] else w)/scale
                size=d['size']/scale
                oldw,oldh=w,h
                name=self.action.split('_')[-1]
                if self.action.startswith('corner'):
                    sx=-1 if name in {'bl','tl'} else 1
                    sy=-1 if name in {'bl','br'} else 1
                    size=clamp(size+(sx*dx if d['vertical'] else sy*dy/.62)/scale,70,420)
                    length+=(sy*dy if d['vertical'] else sx*dx)/scale
                elif not d['vertical'] and name=='top':size=clamp(size+dy/(.62*scale),70,420)
                elif d['vertical'] and name in {'left','right'}:size=clamp(size+(dx if name=='right' else -dx)/scale,70,420)
                elif d['vertical']:length+=(dy if name=='top' else -dy)/scale
                else:length+=(dx if name=='right' else -dx)/scale
                length=max(120,length)
                setattr(s,self.prop+'_custom',True)
                setattr(s,self.prop,(px,py,length,size))
                resized=layout(c)
                if resized:w,h=resized['rect'][2:]
                if name in {'left','bl','tl'}:x+=oldw-w
                if name in {'bottom','bl','br'}:y+=oldh-h
            px=clamp((x-left)/max(1,aw-w),0,1);py=clamp((y-bottom)/max(1,ah-h),0,1)
            setattr(s,self.prop,(px,py,length,size))
            self.area.tag_redraw()
            if event.type=='LEFTMOUSE':return self.finish(c)
        return {'RUNNING_MODAL'}

class IR_OT_thumbnail_reset(bpy.types.Operator):
    bl_idname='image_reconstruction.thumbnail_reset'
    bl_label='Reset Thumbnail Layout'
    bl_description='Restore only the current orientation to its default position and size; the other layout is kept'
    bl_options={'UNDO'}
    def execute(self,context):
        s=settings(context.scene)
        setattr(s,storage(s),(0,.5,600,140) if s.thumbnail_orientation=='VERTICAL' else (.5,0,940,140))
        setattr(s,storage(s)+'_custom',False)
        if context.area:context.area.tag_redraw()
        return {'FINISHED'}

class IR_OT_thumbnail_hover(bpy.types.Operator):
    bl_idname='image_reconstruction.thumbnail_hover'
    bl_label='Thumbnail Resize Cursor'
    @classmethod
    def poll(cls,c):return c.area is not None and c.area.type=='IMAGE_EDITOR' and c.region is not None and c.region.type=='WINDOW'
    def invoke(self,c,event):
        data=hit(c,event.mouse_x,event.mouse_y)
        action=handle(data,event.mouse_x-c.region.x,event.mouse_y-c.region.y) if data else None
        cursor='DEFAULT'
        if data and not action and any(contains(data[k],event.mouse_x-c.region.x,event.mouse_y-c.region.y) for k in ('prev','next')):
            cursor='HAND_POINT'
        if action:
            if action.startswith('corner'):cursor='SCROLL_XY'
            elif action.startswith('edge'):cursor='MOVE_Y' if action in {'edge_top','edge_bottom'} else 'MOVE_X'
            elif action=='grip':cursor='HAND'
        c.window.cursor_set(cursor)
        return {'PASS_THROUGH'}

class IR_OT_thumbnail_scroll(bpy.types.Operator):
    bl_idname='image_reconstruction.thumbnail_scroll'
    bl_label='Scroll Image Thumbnails'
    @classmethod
    def poll(cls,context):
        return canvas_poll(context)
    def invoke(self,context,event):
        data=hit(context,event.mouse_x,event.mouse_y)
        if not data:return {'PASS_THROUGH'}
        scroll(context,data,-1 if event.type in {'WHEELUPMOUSE','WHEELINMOUSE'} else 1)
        return {'FINISHED'}

def register():
    global _handler
    bpy.utils.register_class(IR_OT_thumbnail_transform)
    bpy.utils.register_class(IR_OT_thumbnail_reset)
    bpy.utils.register_class(IR_OT_thumbnail_scroll)
    bpy.utils.register_class(IR_OT_thumbnail_hover)
    _handler=bpy.types.SpaceImageEditor.draw_handler_add(draw,(),'WINDOW','POST_PIXEL')
    config=bpy.context.window_manager.keyconfigs.addon
    if config:
        km=config.keymaps.new(name='Image',space_type='IMAGE_EDITOR')
        item=km.keymap_items.new(IR_OT_thumbnail_hover.bl_idname,'MOUSEMOVE','ANY',head=True)
        _keymaps.append((km,item))
        for event in ('WHEELUPMOUSE','WHEELDOWNMOUSE','WHEELINMOUSE','WHEELOUTMOUSE'):
            item=km.keymap_items.new(IR_OT_thumbnail_scroll.bl_idname,event,'PRESS',head=True)
            _keymaps.append((km,item))
    bpy.app.handlers.load_pre.append(clear)

def unregister():
    global _handler
    if _handler is not None:bpy.types.SpaceImageEditor.draw_handler_remove(_handler,'WINDOW')
    _handler=None
    for km,item in _keymaps:km.keymap_items.remove(item)
    _keymaps.clear()
    if clear in bpy.app.handlers.load_pre:bpy.app.handlers.load_pre.remove(clear)
    clear()
    bpy.utils.unregister_class(IR_OT_thumbnail_hover)
    bpy.utils.unregister_class(IR_OT_thumbnail_scroll)
    bpy.utils.unregister_class(IR_OT_thumbnail_reset)
    bpy.utils.unregister_class(IR_OT_thumbnail_transform)
