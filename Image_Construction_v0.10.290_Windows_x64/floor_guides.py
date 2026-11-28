"""Image-space floor guides; links use stable marker IDs, never renameable labels."""
from .i18n import iface as _ir_iface

import json,math

import bpy,gpu,blf

from mathutils import Matrix,Vector

from gpu_extras.batch import batch_for_shader

from bpy.props import EnumProperty,BoolProperty

from .perspective import clipped_guide
DEFAULT_GUIDES=(.19,.26,.51,.34,.235,.595,.515,.555,.58,.34,.82,.26,.575,.555,.775,.595)

_handler=None





def links(s):

    try:

        value=json.loads(s.floor_guide_links)

        return value if isinstance(value,list) and len(value)==8 else ['']*8

    except ValueError:return ['']*8





def projected_markers(s):

    """Predictions from an unchanged calibration, never calibration observations."""

    if s.floor_method!='GUIDES' or not s.solution:return {}

    image=next((i for i in s.images if i.uid==s.floor_guide_image),None)

    if not image:return {}

    from .addon import project

    from .orientation import calibration_fingerprint

    try:result=json.loads(s.solution)

    except ValueError:return {}

    if result.get('calibration_fingerprint')!=calibration_fingerprint(project(s,include_orientation=False)):return {}

    base=result.get('alignment_base',{});camera=base.get('cameras',{}).get(image.uid)

    if not camera:return {}

    placed={o.point_id for o in s.observations if o.image_id==image.uid}

    rotation=Matrix(camera['world_to_camera']);center=Vector(camera['center']);f=camera['focal_px'];predictions={}

    for point in s.points:

        if point.uid in placed or point.uid not in base.get('points',{}):continue

        q=rotation@(Vector(base['points'][point.uid])-center)

        if q.z<=1e-8:continue

        u=(f*q.x/q.z+image.width/2)/image.width;v=1-(f*q.y/q.z+image.height/2)/image.height

        if math.isfinite(u) and math.isfinite(v) and 0<=u<=1 and 0<=v<=1:predictions[point.uid]=(u,v)

    return predictions





def marker_positions(s):

    image=next((i for i in s.images if i.uid==s.floor_guide_image),None)

    positions=projected_markers(s)

    if image:

        ids={p.uid for p in s.points}

        for o in s.observations:

            if o.image_id==image.uid and o.point_id in ids:

                positions[o.point_id]=((o.x+.5)/image.width,1-(o.y+.5)/image.height)

    return positions





def resolved(s):

    g=list(s.floor_guide_points);points=[g[i:i+2] for i in range(0,16,2)];missing=[]

    attached=links(s)

    positions=marker_positions(s) if any(attached) else {}

    for i,uid in enumerate(attached):

        if not uid:continue

        if uid in positions:points[i]=list(positions[uid])

        else:missing.append(i)

    return points,missing





def settings_payload(s):

    points,missing=resolved(s)

    return dict(image_id=s.floor_guide_image,points=points,missing=missing)





def update(s,c):

    from .addon import ground_adjusted

    ground_adjusted(s,c)

    if c.area:c.area.tag_redraw()





def active(c):

    from .workflow import canvas_poll

    return canvas_poll(c) and c.scene.image_reconstruction.floor_method=='GUIDES'





class IR_OT_floor_source(bpy.types.Operator):

    reset:BoolProperty(default=False,options={'HIDDEN'})

    bl_idname='image_reconstruction.floor_guide_source'

    bl_label='Use Selected Image'

    bl_description='Use the selected calibrated image for floor guides. Changing the reference image resets the guides and their links'

    bl_options={'UNDO'}

    @classmethod

    def poll(cls,c):

        from .projects import is_active,mode

        return bool(c.scene and is_active(c.scene) and mode(c.scene)=='RECONSTRUCTION')

    def execute(self,c):

        from .addon import selected

        s=c.scene.image_reconstruction;image,_,_=selected(s)

        result=json.loads(s.solution) if s.solution else {}

        if not image or image.uid not in result.get('alignment_base',{}).get('cameras',{}):

            self.report({'ERROR'},_ir_iface('Select an image included in the completed calibration.'));return {'CANCELLED'}

        if self.reset or image.uid!=s.floor_guide_image:

            s.floor_guide_image=image.uid;s.floor_guide_points=DEFAULT_GUIDES;s.floor_guide_links=json.dumps(['']*8)

        # Editing is enabled by locking all markers.

        update(s,c);return {'FINISHED'}





class IR_OT_floor_link(bpy.types.Operator):

    bl_idname='image_reconstruction.floor_guide_link'

    bl_label='Link Selected Marker'

    bl_description='Attach the endpoint to a placed mark or faint calibrated projection in the reference image; no calibration mark is added'

    bl_options={'UNDO'}

    action:EnumProperty(items=[('LINK','Link','Attach the selected marker'),('FREE','Detach','Keep the current endpoint position without a link')])

    @classmethod

    def poll(cls,c):

        from .projects import is_active,mode

        return bool(c.scene and is_active(c.scene) and mode(c.scene)=='RECONSTRUCTION')

    def execute(self,c):

        from .addon import selected

        s=c.scene.image_reconstruction;i=int(s.floor_guide_endpoint);current=links(s);positions,_=resolved(s)

        if self.action=='FREE':

            g=list(s.floor_guide_points);g[2*i:2*i+2]=positions[i];s.floor_guide_points=g;current[i]=''

        else:

            _,p,_=selected(s)

            if not p or p.uid not in marker_positions(s):

                self.report({'ERROR'},_ir_iface('Select a placed mark or a valid projected marker in the reference image.'));return {'CANCELLED'}

            current[i]=p.uid

        s.floor_guide_links=json.dumps(current);update(s,c);return {'FINISHED'}





class IR_OT_floor_drag(bpy.types.Operator):

    bl_idname='image_reconstruction.floor_guide_drag'

    bl_label='Move Floor Axis'

    bl_options={'UNDO','BLOCKING'}

    @classmethod

    def poll(cls,c):
        from .addon import all_markers_locked
        return active(c) and all_markers_locked(c.scene.image_reconstruction)

    def invoke(self,c,event):

        from .addon import selected

        from .workflow import canvas_bounds

        s=c.scene.image_reconstruction;image,_,_=selected(s)

        if not image or image.uid!=s.floor_guide_image or c.space_data.image!=image.image:return {'CANCELLED'}

        x=event.mouse_x-c.region.x;y=event.mouse_y-c.region.y;left,right=canvas_bounds(c.area,c.region)

        if not left<=x<=right or not 0<=y<=c.region.height:return {'CANCELLED'}

        points,_=resolved(s);view=c.region.view2d

        distance,i=min((math.dist(view.view_to_region(*p,clip=False),(x,y)),i) for i,p in enumerate(points))

        if distance>14*c.preferences.system.ui_scale:return {'CANCELLED'}

        self.i=i;self.scene=c.scene;self.area=c.area;self.image=image.uid

        self.before=(tuple(s.floor_guide_points),s.floor_guide_links)

        s.floor_guide_endpoint=str(i)

        from . import interaction_hints
        interaction_hints.drag(c,'Move Floor Guide | Alt: Skip Snap | Release LMB: Confirm | Esc / RMB: Cancel')
        c.window_manager.modal_handler_add(self);return {'RUNNING_MODAL'}

    def modal(self,c,event):

        from .addon import selected

        s=self.scene.image_reconstruction;image,_,_=selected(s)

        from .addon import all_markers_locked
        if not all_markers_locked(s) or c.scene!=self.scene or c.area!=self.area or not image or image.uid!=self.image or event.type in {'ESC','RIGHTMOUSE'}:

            from . import interaction_hints
            interaction_hints.finish(c)
            s.floor_guide_points,s.floor_guide_links=self.before;update(s,c);return {'CANCELLED'}

        if event.type=='MOUSEMOVE' or event.type=='LEFTMOUSE' and event.value=='RELEASE':

            x=event.mouse_x-c.region.x;y=event.mouse_y-c.region.y;view=c.region.view2d

            p=tuple(max(-2,min(3,v)) for v in view.region_to_view(x,y))

            current=links(s);current[self.i]=''

            if event.type=='LEFTMOUSE' and s.floor_guide_snap and not event.alt:

                candidates=[]

                for uid,uv in marker_positions(s).items():

                    candidates.append((math.dist(view.view_to_region(*uv,clip=False),(x,y)),uid))

                if candidates:

                    distance,uid=min(candidates)

                    if distance<=12*c.preferences.system.ui_scale:current[self.i]=uid

            g=list(s.floor_guide_points);g[2*self.i:2*self.i+2]=p;s.floor_guide_points=g;s.floor_guide_links=json.dumps(current)

            update(s,c)

            if event.type=='LEFTMOUSE':
                from . import interaction_hints
                interaction_hints.finish(c)
                return {'FINISHED'}

        return {'RUNNING_MODAL'}





def draw_lock_notice(layout,s):
    from .addon import all_markers_locked,wrapped
    if all_markers_locked(s):return
    warning=layout.box()
    title=warning.row();title.alert=True
    title.label(text='Marker Locks Required',icon='ERROR')
    wrapped(warning,'Lock all markers to edit the floor axes.',max(20,int(bpy.context.region.width/7.4)-6))
    button=warning.row();button.enabled=bool(s.points)
    button.operator('image_reconstruction.lock_points',text=_ir_iface(f'Lock All Markers ({len(s.points)})'),icon='LOCKED')


def draw_controls(layout,s):

    image=next((i for i in s.images if i.uid==s.floor_guide_image),None)

    layout.label(text='Reference: '+(image.name if image else 'Not Selected'))

    layout.operator('image_reconstruction.floor_guide_source',icon='IMAGE_DATA')

    col=layout.column();col.enabled=image is not None

    col.prop(s,'floor_guide_snap')

    col.operator('image_reconstruction.floor_guide_source',text='Reset Axes On Selected Image',icon='LOOP_BACK').reset=True

    planar=[axis for axis in 'XYZ' if axis!=s.floor_normal]
    if s.floor_guide_swap:planar.reverse()
    layout.label(text=_ir_iface('Axis A: '+planar[0]+'    Axis B: '+planar[1]))
    layout.prop(s,'floor_guide_swap')
    row=layout.row(align=True);row.prop(s,'floor_guide_reverse_a');row.prop(s,'floor_guide_reverse_b')
    anchor=layout.split(factor=.55,align=True)
    anchor.label(text='Floor Height Marker')
    from .ui import marker_selector
    marker_selector(anchor,s,'floor_anchor',text='')





def direction_colors(directions,rotation,normal):
    from .perspective import COLORS
    neutral=(.8,.8,.8,1)
    colors=[]
    for direction in directions:
        local=rotation@Vector(direction)
        local.normalize()
        axis=max(range(3),key=lambda i:abs(local[i]))
        # Oblique floor edges need not coincide with either orthogonal world axis.
        colors.append(COLORS[axis] if axis!='XYZ'.index(normal) and abs(local[axis])>=math.cos(math.radians(10)) else neutral)
    return tuple(colors)


def guide_colors(s):
    from .addon import current_solution,project
    from .orientation import direction_floor,frame
    neutral=((.8,.8,.8,1),)*2
    result=current_solution(s)
    if not result or not result.get('orientation_preview'):return neutral
    try:
        payload=project(s);axes=dict(payload['axes']);base=result['alignment_base']
        axes.update(direction_floor(base,payload,axes))
        rotation,_,_=frame(base['points'],axes)
        return direction_colors((axes['guide_heading'],axes['guide_other']),Matrix(rotation),s.floor_normal)
    except (ValueError,KeyError):return neutral


def valid_extensions(s):
    from .addon import project
    from .orientation import calibration_fingerprint,direction_floor
    if not s.solution:return False
    try:
        result=json.loads(s.solution);payload=project(s)
        if result.get('calibration_fingerprint')!=calibration_fingerprint(payload):return False
        direction_floor(result['alignment_base'],payload,payload['axes'])
        return True
    except (ValueError,KeyError):return False


def draw():

    c=bpy.context

    if not active(c):return

    from .addon import selected,contrast_lines,contrast_label,draw_marker_lock

    s=c.scene.image_reconstruction;image,_,_=selected(s)

    if not image or image.uid!=s.floor_guide_image or c.space_data.image!=image.image:return

    points,missing=resolved(s);attached=links(s);view=c.region.view2d

    shader=gpu.shader.from_builtin('UNIFORM_COLOR');blend=gpu.state.blend_get()

    try:

        gpu.state.blend_set('ALPHA')

        # X-ray references are deliberately faint and have no opaque label backing.

        names={p.uid:p.name for p in s.points}
        locked={p.uid for p in s.points if p.locked}

        from .workflow import canvas_bounds

        left,right=canvas_bounds(c.area,c.region)

        for uid,uv in projected_markers(s).items():

            x,y=view.view_to_region(*uv,clip=False)

            if not left+7<=x<=right-7 or not 8<=y<=c.region.height-8:continue

            radius=5*c.preferences.system.ui_scale

            ring=[(x+radius*math.cos(j*math.tau/24),y+radius*math.sin(j*math.tau/24)) for j in range(25)]

            shader.bind();shader.uniform_float('color',(.8,.9,1,.23))

            batch_for_shader(shader,'LINE_STRIP',{'pos':ring}).draw(shader)

            blf.size(0,11*c.preferences.system.ui_scale);blf.color(0,.8,.9,1,.28)

            label_x=x+8
            if uid in locked:label_x+=draw_marker_lock(shader,label_x,y+7,(.8,.9,1,.28),c.preferences.system.ui_scale,backing=False)
            blf.position(0,label_x,y+7,0);blf.draw(0,names[uid])

        colors=guide_colors(s)
        positions=[view.view_to_region(*p,clip=False) for p in points]
        if valid_extensions(s):
            old_width=gpu.state.line_width_get()
            try:
                gpu.state.line_width_set(1)
                for i in (0,2,4,6):
                    segment=clipped_guide(positions[i],positions[i+1],(left,0,right,c.region.height))
                    if segment:
                        shader.bind();shader.uniform_float('color',(*colors[0 if i<4 else 1][:3],.22))
                        batch_for_shader(shader,'LINES',{'pos':segment}).draw(shader)
            finally:gpu.state.line_width_set(old_width)

        for i in (0,2,4,6):

            color=colors[0 if i<4 else 1]

            contrast_lines(shader,positions[i:i+2],color)

        for i,(x,y) in enumerate(positions):

            color=(1,.25,.2,1) if i in missing else colors[0 if i<4 else 1]

            radius=6*c.preferences.system.ui_scale

            for r in ([radius,radius+3] if attached[i] else [radius]):

                vertices=[(x+r*math.cos(j*math.tau/24),y+r*math.sin(j*math.tau/24)) for j in range(25)]

                contrast_lines(shader,[v for a,b in zip(vertices,vertices[1:]) for v in (a,b)],color)

            contrast_label(x+10,y-18,color,('A' if i<4 else 'B')+str(i%4+1))

    finally:gpu.state.blend_set(blend)





CLASSES=(IR_OT_floor_source,IR_OT_floor_link,IR_OT_floor_drag)

def register():

    global _handler

    for cls in CLASSES:bpy.utils.register_class(cls)

    _handler=bpy.types.SpaceImageEditor.draw_handler_add(draw,(),'WINDOW','POST_PIXEL')



def unregister():

    global _handler

    if _handler is not None:bpy.types.SpaceImageEditor.draw_handler_remove(_handler,'WINDOW');_handler=None

    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)

