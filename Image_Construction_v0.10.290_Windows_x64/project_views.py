"""Managed camera-view layouts, scoped to one original editor area."""
from .i18n import iface as _ir_iface
import json
import math
import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty

_groups = {}
_busy = set()
_jobs = set()
KEY = 'ic_project_view_layout'


def image_entries(scene):
    from .projects import mode
    return list(scene.ic_match_views) if mode(scene)=='PERSPECTIVE' else list(scene.image_reconstruction.images)


def cameras(scene,limit=None):
    from .projects import mode
    if mode(scene)=='PERSPECTIVE':
        values = [entry.camera for entry in image_entries(scene)[:limit]]
    else:
        from .addon import generated_objects
        available = {obj.get('ir_image_id'):obj for obj in generated_objects(scene) if obj.type=='CAMERA'}
        values = [available.get(entry.uid) for entry in image_entries(scene)[:limit]]
    if any(not obj or obj.type!='CAMERA' or obj.name not in scene.objects for obj in values):
        raise ValueError('Create or update the project cameras for all images before creating views.')
    return values


def view_count(method, count, images, round_even=True):
    value = images if method=='IMAGES' else count
    return max(2, value + (value%2 if method=='IMAGES' and round_even else 0))


def dimensions(screen):
    return max(a.x+a.width for a in screen.areas), max(a.y+a.height for a in screen.areas)


def area_map(screen):
    return {area.as_pointer():area for area in screen.areas}


def group(screen):
    key=screen.as_pointer()
    if key in _groups:return _groups[key]
    raw=screen.get(KEY)
    if not raw:return None
    try:
        saved=json.loads(raw);width,height=dimensions(screen);mapping={}
        for token,(x,y) in saved['centers'].items():
            found=[a for a in screen.areas if a.x<=x*width<a.x+a.width and a.y<=y*height<a.y+a.height]
            if len(found)!=1 or found[0].type!='VIEW_3D':return None
            mapping[token]=found[0].as_pointer()
        if len(set(mapping.values()))!=len(mapping):return None
        result=dict(root=mapping[saved['root']],members=set(mapping.values()),
                    steps=[(mapping[a],mapping[b]) for a,b in saved['steps']],base=saved['base'])
        token=saved.get('sync',saved['root'])
        result['sync']=mapping.get(token) if token else None
        _groups[key]=result
        return result
    except (ValueError,KeyError,TypeError):return None


def managed_area(screen, area):
    state=group(screen)
    return bool(state and area.as_pointer() in state['members'])


def follows_editor(screen,area):
    state=group(screen)
    return not state or area.as_pointer() not in state['members'] or state.get('sync',state['root'])==area.as_pointer()


def editor_camera(scene):
    from .projects import mode
    if mode(scene)=='PERSPECTIVE':
        index=scene.ic_match_index
        camera=scene.ic_match_views[index].camera if 0<=index<len(scene.ic_match_views) else None
    else:
        from .addon import generated_objects
        s=scene.image_reconstruction
        uid=s.images[s.image_index].uid if 0<=s.image_index<len(s.images) else None
        camera=next((obj for obj in generated_objects(scene) if obj.type=='CAMERA' and obj.get('ir_image_id')==uid),None)
    return camera if camera and camera.type=='CAMERA' and camera.name in scene.objects else None


def sync_checked(self):
    c=bpy.context
    return bool(c.area and c.screen and managed_area(c.screen,c.area) and follows_editor(c.screen,c.area))


def set_sync(self,value):
    c=bpy.context
    if not c.area or not managed_area(c.screen,c.area) or c.screen.as_pointer() in _busy:return
    state=group(c.screen)
    if value:
        state['sync']=c.area.as_pointer()
        camera=editor_camera(c.scene)
        if camera:
            c.area.spaces.active.use_local_camera=True;c.area.spaces.active.camera=camera
    elif state.get('sync',state['root'])==c.area.as_pointer():state['sync']=None
    save_group(c.screen)
    from .camera_link import remember
    remember(c.scene)
    for area in c.screen.areas:area.tag_redraw()


def save_group(screen):
    state=_groups.get(screen.as_pointer())
    if not state:return
    areas=area_map(screen)
    if not state['members'].issubset(areas):return
    width,height=dimensions(screen)
    saved=dict(root=str(state['root']),base=state['base'],sync=str(state.get('sync',state['root'])) if state.get('sync',state['root']) else None,
        steps=[(str(a),str(b)) for a,b in state['steps']],
        centers={str(p):[(areas[p].x+areas[p].width*.5)/width,(areas[p].y+areas[p].height*.5)/height] for p in state['members']})
    screen[KEY]=json.dumps(saved)


def clear_group(screen):
    _groups.pop(screen.as_pointer(),None)
    if KEY in screen:del screen[KEY]


def grid(count,width,height):
    ui=bpy.context.preferences.system.ui_scale or 1
    max_cols=max(1,int(width/(180*ui)));max_rows=max(1,int(height/(140*ui)))
    if count>max_cols*max_rows:
        raise ValueError('That many views will not fit here. Use fewer views or enlarge this viewport.')
    options=[]
    for rows in range(1,min(count,max_rows)+1):
        counts=[count//rows+(i<count%rows) for i in range(rows)]
        if max(counts)>max_cols or height*min(counts)/count<140*ui:continue
        score=sum(abs(math.log((width/n)/(height*n/count)/1.4))*n for n in counts)/count
        options.append((score,counts))
    if not options:raise ValueError('That layout will not fit here. Use fewer views or enlarge this viewport.')
    counts=min(options,key=lambda item:item[0])[1]
    def row_plan(n):
        if n==1:return None
        first=n//2
        return ('VERTICAL',first/n,row_plan(first),row_plan(n-first))
    def rows_plan(values):
        if len(values)==1:return row_plan(values[0])
        cut=len(values)//2;first=values[:cut];second=values[cut:]
        return ('HORIZONTAL',sum(first)/sum(values),rows_plan(first),rows_plan(second))
    return rows_plan(counts)


def adjacent(a,b):
    tolerance=8*(bpy.context.preferences.system.ui_scale or 1)
    horizontal=abs(a.y-b.y)<=2 and abs(a.height-b.height)<=2 and min(abs(a.x+a.width-b.x),abs(b.x+b.width-a.x))<=tolerance
    vertical=abs(a.x-b.x)<=2 and abs(a.width-b.width)<=2 and min(abs(a.y+a.height-b.y),abs(b.y+b.height-a.y))<=tolerance
    return horizontal or vertical


class LayoutJob:
    def __init__(self,context,count=None):
        self.window=context.window;self.screen=context.screen;self.scene=context.scene
        self.key=self.screen.as_pointer();self.count=count;self.pending=None;self.queue=[];self.waits=0
        existing=group(self.screen)
        if existing and context.area.as_pointer() not in existing['members']:
            raise ValueError('Use Create Views in an existing project pane to update its layout, or collapse it first.')
        if context.area.spaces.active.region_quadviews:
            raise ValueError('Exit Blender Quad View before creating project views.')
        self.camera_list=cameras(self.scene,count) if count else []
        if existing:
            areas=area_map(self.screen)
            if not existing['members'].issubset(areas) or any(areas[p].type!='VIEW_3D' for p in existing['members']):
                raise ValueError('The generated layout was changed manually. Restore its viewports before updating or collapsing it.')
            members=[areas[p] for p in existing['members']]
            width=max(a.x+a.width for a in members)-min(a.x for a in members)
            height=max(a.y+a.height for a in members)-min(a.y for a in members)
        else:
            width,height=context.area.width,context.area.height
        self.shape=grid(count,width,height) if count else None
        if existing:self.state=existing
        elif count:
            space=context.area.spaces.active
            self.state=dict(root=context.area.as_pointer(),members={context.area.as_pointer()},steps=[],
                sync=context.area.as_pointer(),
                base=dict(local=space.use_local_camera,camera=space.camera.name if space.camera else '',sidebar=space.show_region_ui))
            _groups[self.key]=self.state
        else:raise ValueError('There is no generated layout to collapse.')
        self.phase='JOIN'
        _busy.add(self.key);_jobs.add(self)
        from .view_translator import stop
        stop()

    def step(self):
        if self.window.screen!=self.screen or self.window.scene!=self.scene:
            raise ValueError('View layout paused because the active screen or project changed.')
        areas=area_map(self.screen)
        if self.phase=='SIDEBAR':
            ready=True
            for pointer in self.state['members']:
                area=areas[pointer]
                region=next((r for r in area.regions if r.type=='UI'),None)
                try:
                    if region is None or region.width<=1:ready=False
                    else:region.active_panel_category='Image Construction'
                except (TypeError,ValueError,RuntimeError):ready=False
                area.tag_redraw()
            if not ready and self.waits<30:
                self.waits+=1;return False
            for pointer in self.state['members']:
                areas[pointer].spaces.active.show_region_ui=self.state['base']['sidebar'] if pointer==self.state['root'] else False
                areas[pointer].spaces.active.show_region_toolbar=False
            save_group(self.screen)
            self.finish();return True
        if self.pending:
            kind,details=self.pending
            if kind=='JOIN':
                keep,remove=details
                if remove in areas:return self.wait()
                if keep not in areas:raise ValueError('Blender could not preserve the original project viewport.')
                self.state['steps'].pop();self.state['members'].discard(remove)
            else:
                old,new,plan=details
                direction,factor,first,second=plan
                if old not in areas or new not in areas:raise ValueError('A generated viewport is missing.')
                if min(areas[new].width,areas[new].height)<=1:return self.wait()
                # Blender keeps the original area on either side, depending on direction.
                ordered=sorted((old,new),key=lambda p:areas[p].x if direction=='VERTICAL' else areas[p].y)
                self.queue.extend([(ordered[0],first),(ordered[1],second)])
            self.pending=None;self.waits=0
            save_group(self.screen)
            return False
        if self.phase=='JOIN':
            if self.state['steps']:
                keep,remove=self.state['steps'][-1]
                if keep not in areas or remove not in areas or not adjacent(areas[keep],areas[remove]):
                    raise ValueError('These panes are no longer adjoining. Collapse was stopped to preserve other editors.')
                a,b=areas[keep],areas[remove]
                with bpy.context.temp_override(window=self.window,area=a):
                    result=bpy.ops.screen.area_join(source_xy=(a.x+a.width//2,a.y+a.height//2),target_xy=(b.x+b.width//2,b.y+b.height//2))
                if result!={'FINISHED'}:raise ValueError('Blender could not join the project panes.')
                self.pending=('JOIN',(keep,remove));return False
            root=areas.get(self.state['root'])
            if root is None:raise ValueError('The original project viewport is missing.')
            if self.count is None:
                space=root.spaces.active;base=self.state['base']
                space.use_local_camera=base['local']
                space.camera=self.scene.objects.get(base['camera']) or self.scene.camera
                space.show_region_ui=base['sidebar']
                clear_group(self.screen)
                self.finish();return True
            if self.state.get('sync',self.state['root']) is not None:self.state['sync']=self.state['root']
            self.queue=[(self.state['root'],self.shape)];self.phase='SPLIT'
        if self.queue:
            pointer,plan=self.queue.pop(0)
            if plan is None:return False
            area=areas.get(pointer)
            if not area or area.type!='VIEW_3D':raise ValueError('A project viewport is no longer available.')
            direction,factor,first,second=plan
            before=set(areas)
            with bpy.context.temp_override(window=self.window,area=area):
                result=bpy.ops.screen.area_split(direction=direction,factor=factor)
            added=set(area_map(self.screen))-before
            if result!={'FINISHED'} or len(added)!=1:raise ValueError('Blender could not split this viewport. Try fewer views.')
            new=added.pop();self.state['members'].add(new);self.state['steps'].append((pointer,new))
            self.pending=('SPLIT',(pointer,new,plan));return False
        # Independent local cameras prevent timeline/image navigation from replacing all views.
        panes=sorted((areas[p] for p in self.state['members']),key=lambda a:(-a.y,a.x))
        synced=self.state.get('sync',self.state['root']);active=editor_camera(self.scene) if synced else None
        remaining=[camera for camera in self.camera_list if camera!=active] or self.camera_list
        index=0
        for area in panes:
            space=area.spaces.active;space.use_local_camera=True
            if area.as_pointer()==synced and active:space.camera=active
            else:
                space.camera=remaining[index%len(remaining)] if active else self.camera_list[index%len(self.camera_list)]
                index+=1
            space.region_3d.view_perspective='CAMERA'
            space.region_3d.view_camera_offset=(0,0);space.region_3d.view_camera_zoom=0
            # Sidebar categories become available after the region has drawn.
            # Select our tab first, then restore the intended closed/open state.
            space.show_region_ui=True
            area.tag_redraw()
        save_group(self.screen)
        from .camera_link import remember
        remember(self.scene)
        self.phase='SIDEBAR';self.waits=0;return False

    def wait(self):
        self.waits+=1
        if self.waits>100:raise ValueError('Blender did not finish updating the viewport layout. Try Collapse Views.')
        return False

    def finish(self):
        _busy.discard(self.key);_jobs.discard(self)
        for area in self.screen.areas:area.tag_redraw()


class LayoutOperator:
    def begin(self,context,count):
        try:self.job=LayoutJob(context,count)
        except (ValueError,RuntimeError) as error:
            self.report({'WARNING'},_ir_iface(str(error)));return {'CANCELLED'}
        self.timer=context.window_manager.event_timer_add(.08,window=context.window)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self,context,event):
        if event.type!='TIMER':return {'PASS_THROUGH'}
        try:
            if not self.job.step():return {'PASS_THROUGH'}
        except (ValueError,RuntimeError,ReferenceError) as error:
            self.job.finish()
            self.report({'WARNING'},_ir_iface(str(error)))
            context.window_manager.event_timer_remove(self.timer)
            return {'CANCELLED'}
        context.window_manager.event_timer_remove(self.timer)
        return {'FINISHED'}

    def cancel(self,context):
        self.job.finish();context.window_manager.event_timer_remove(self.timer)


class IC_OT_create_views(LayoutOperator,bpy.types.Operator):
    bl_idname='image_construction.create_views'
    bl_label='Create Views'
    bl_description='Split this viewport into project camera views, or replace its existing generated layout'
    method:EnumProperty(name='Create By',items=[('IMAGES','Number of Images','Use the full image count'),('MANUAL','Manual','Choose the total number of views')],default='IMAGES')
    count:IntProperty(name='Number of Views',default=4,min=2,soft_max=16)
    round_even:BoolProperty(name='Round Up to Even',default=True,description='Round odd view counts up to the next even number; turn off for the exact count')

    @classmethod
    def poll(cls,c):
        return bool(c.area and c.area.type=='VIEW_3D' and c.screen.as_pointer() not in _busy and len(image_entries(c.scene))>1)

    def invoke(self,c,event):return c.window_manager.invoke_props_dialog(self,width=340)

    def draw(self,c):
        self.layout.prop(self,'method')
        if self.method=='MANUAL':self.layout.prop(self,'count')
        if self.method=='IMAGES':self.layout.prop(self,'round_even')
        total=view_count(self.method,self.count,len(image_entries(c.scene)),self.round_even)
        self.layout.label(text=_ir_iface(f'{total} views in total.'))
        if group(c.screen):self.layout.label(text='Replaces the existing project view layout.')

    def execute(self,c):
        return self.begin(c,view_count(self.method,self.count,len(image_entries(c.scene)),self.round_even))


class IC_OT_collapse_views(LayoutOperator,bpy.types.Operator):
    bl_idname='image_construction.collapse_views'
    bl_label='Collapse Views'
    bl_description='Return the generated project panes to one viewport, keeping other editors'
    @classmethod
    def poll(cls,c):
        return bool(c.area and c.area.type=='VIEW_3D' and c.screen.as_pointer() not in _busy and managed_area(c.screen,c.area))
    def execute(self,c):return self.begin(c,None)


def draw_panel(layout,context):
    row=layout.row();row.operator_context='INVOKE_DEFAULT'
    row.operator('image_construction.create_views',icon='SPLIT_VERTICAL')
    state=group(context.screen)
    if state and managed_area(context.screen,context.area):
        row=layout.row();row.enabled=context.screen.as_pointer() not in _busy
        row.prop(context.window_manager,'ic_project_view_sync',text='Main View')
        row=layout.row();row.enabled=context.screen.as_pointer() not in _busy
        row.prop(context.window_manager,'ic_project_view_image',text='Image')
        row=layout.row();row.alert=True
        row.operator('image_construction.collapse_views',icon='FULLSCREEN_EXIT')



_image_items={}


def image_cameras(scene):
    from .projects import mode
    entries=image_entries(scene)
    if mode(scene)=='PERSPECTIVE':return [(i,e,e.camera) for i,e in enumerate(entries)]
    from .addon import generated_objects
    lookup={o.get('ir_image_id'):o for o in generated_objects(scene) if o.type=='CAMERA'}
    return [(i,e,lookup.get(e.uid)) for i,e in enumerate(entries)]


def image_choices(self,context):
    if not context:return []
    items=[(str(i),f'{i+1}. {entry.name}', 'Display this image in this viewport',i)
        for i,entry,camera in image_cameras(context.scene) if camera and camera.name in context.scene.objects]
    key=tuple(items)
    return _image_items.setdefault(key,items)


def displayed_image(self):
    c=bpy.context
    if not c.area or c.area.type!='VIEW_3D':return 0
    space=c.area.spaces.active
    camera=space.camera if space.use_local_camera else c.scene.camera
    return next((i for i,e,cam in image_cameras(c.scene) if cam==camera),0)


def set_displayed_image(self,value):
    c=bpy.context
    if not c.area or not managed_area(c.screen,c.area) or c.screen.as_pointer() in _busy:return
    camera=next((cam for i,e,cam in image_cameras(c.scene) if i==value),None)
    if not camera or camera.name not in c.scene.objects:return
    space=c.area.spaces.active;space.use_local_camera=True;space.camera=camera
    space.region_3d.view_perspective='CAMERA'
    if follows_editor(c.screen,c.area):
        from .projects import mode
        if mode(c.scene)=='PERSPECTIVE':c.scene.ic_match_index=value
        else:c.scene.image_reconstruction.image_index=value
        c.scene.camera=camera
    from .camera_link import remember
    remember(c.scene)
    c.area.tag_redraw()


class ProjectPanel:
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='Image Construction'
    @classmethod
    def poll(cls,c):
        from .perspective import active
        from .fine_tuning import available
        return active(c) or available(c.scene)


class IC_PT_modeling(ProjectPanel,bpy.types.Panel):
    bl_idname='IC_PT_modeling'
    bl_label='Modeling'
    bl_order=20
    def draw(self,c):
        from .move_along_view import draw_panel as draw_translator
        draw_translator(self.layout)
        draw_panel(self.layout,c)


class IC_PT_project_management(ProjectPanel,bpy.types.Panel):
    bl_idname='IC_PT_project_management'
    bl_label='Project Management'
    bl_order=30
    def draw(self,c):
        self.layout.operator('image_construction.project_export_options',text='Export Project',icon='EXPORT')
        from .project_cleanup import draw
        draw(self.layout,c.scene)


@bpy.app.handlers.persistent
def before_save(*args):
    for screen in bpy.data.screens:save_group(screen)


@bpy.app.handlers.persistent
def after_load(*args):
    _groups.clear();_busy.clear();_jobs.clear()


def register():
    bpy.types.WindowManager.ic_project_view_sync=BoolProperty(name='Main View',get=sync_checked,set=set_sync,
        description='Use this viewport for image selection and camera sync; selecting it transfers sync from the other project pane',options={'SKIP_SAVE'})
    bpy.types.WindowManager.ic_project_view_image=EnumProperty(name='Image',items=image_choices,get=displayed_image,set=set_displayed_image,options={'SKIP_SAVE'})
    for cls in (IC_OT_create_views,IC_OT_collapse_views,IC_PT_modeling,IC_PT_project_management):bpy.utils.register_class(cls)
    bpy.app.handlers.save_pre.append(before_save)
    bpy.app.handlers.load_post.append(after_load)


def unregister():
    for job in list(_jobs):job.finish()
    before_save()
    for handlers,callback in ((bpy.app.handlers.save_pre,before_save),(bpy.app.handlers.load_post,after_load)):
        if callback in handlers:handlers.remove(callback)
    for cls in (IC_PT_project_management,IC_PT_modeling,IC_OT_collapse_views,IC_OT_create_views):bpy.utils.unregister_class(cls)
    _groups.clear();_busy.clear()
    _image_items.clear()
    del bpy.types.WindowManager.ic_project_view_image
    del bpy.types.WindowManager.ic_project_view_sync



