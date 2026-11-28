"""Persistent source-viewport selection and conflict-aware shortcuts."""
from .i18n import iface as _ir_iface
import bpy
import gpu
from bpy.props import BoolProperty
from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_location_3d
from gpu_extras.batch import batch_for_shader

TOGGLE = 'image_construction.view_translator'
DISABLE = 'image_construction.view_translator_disable'
MOVE = 'image_construction.move_along_view'
_session = None
_handler = None
_keymaps = []
_conflict = ''
_disable_conflict = ''
_relevant = {'Window', 'Screen', 'Screen Editing', 'User Interface',
             '3D View', '3D View Generic', 'Object Mode', 'Mesh'}


def redraw():
    wm = bpy.context.window_manager
    if wm:
        for window in wm.windows:
            for area in window.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()


def source(context):
    if not _session or context.window != _session['window'] or context.scene != _session['scene']:
        return None
    # Resolve pointers afresh: closing/joining an editor must not retain stale RNA.
    for area in context.window.screen.areas:
        if area.as_pointer() == _session['area'] and area.type == 'VIEW_3D':
            for region in area.regions:
                if region.type == 'WINDOW' and region.as_pointer() == _session['region']:
                    return area, region
    return None


def enabled(context):
    return source(context) is not None


def snapshot(context, area, region):
    """Copy the chosen projection; subsequent navigation must not replace it."""
    from .move_along_view import source_basis
    with context.temp_override(area=area, region=region):
        view = context.region_data
        if view is None:
            raise ValueError('This viewport has no 3D view to capture.')
        space = area.spaces.active
        eye, forward, perspective = source_basis(context, space, view)
        camera = (space.camera if space.use_local_camera else context.scene.camera) if view.view_perspective == 'CAMERA' else None
        if camera:
            evaluated = camera.evaluated_get(context.evaluated_depsgraph_get())
            frame = evaluated.data.view_frame(scene=context.scene)
            projected = [location_3d_to_region_2d(region, view, evaluated.matrix_world @ point) for point in frame]
            pixels = max(p.x for p in projected)-min(p.x for p in projected) if all(p is not None for p in projected) else region.width
            factor = (max(p.x for p in frame)-min(p.x for p in frame)) / max(pixels, 1)
            if perspective:
                factor /= max(abs(frame[0].z), 1e-8)
        else:
            center = (region.width*.5, region.height*.5)
            a = region_2d_to_location_3d(region, view, center, eye+forward)
            b = region_2d_to_location_3d(region, view, (center[0]+1, center[1]), eye+forward)
            factor = (b-a).length
        return dict(eye=eye.copy(), forward=forward.normalized(), perspective=perspective,
                    camera=camera, pixel_factor=max(factor, 1e-8), extent=max(view.view_distance*2, 1.0))


def captured(context):
    return _session['projection'] if source(context) else None


def source_view_visible(context):
    selected = source(context)
    if not selected or context.area != selected[0] or context.region != selected[1] or context.region_data is None:
        return False
    projection = _session['projection']
    space = context.area.spaces.active
    view = context.region_data
    camera = (space.camera if space.use_local_camera else context.scene.camera) if view.view_perspective == 'CAMERA' else None
    if camera != projection['camera']:
        return False
    from .move_along_view import source_basis
    try:
        eye, forward, perspective = source_basis(context, space, view)
    except (ValueError, ReferenceError):
        return False
    return (perspective == projection['perspective'] and (eye-projection['eye']).length < 1e-5
            and (forward.normalized()-projection['forward']).length < 1e-5)


def project_active(context):
    from .projects import is_active
    return is_active(context.scene)


def stop():
    global _session
    from .move_along_view import _active
    if _active is not None:
        _active.finish(True)
    _session = None
    redraw()


def tick():
    if _session:
        window = next((w for w in bpy.context.window_manager.windows if w == _session['window']), None)
        if window is None or window.scene != _session['scene'] or window.workspace != _session['workspace']:
            stop()
        else:
            with bpy.context.temp_override(window=window):
                if not source(bpy.context) or not project_active(bpy.context):
                    stop()
    return .5


@bpy.app.handlers.persistent
def before_load(*args):
    stop()


class IC_OT_view_translator(bpy.types.Operator):
    bl_idname = TOGGLE
    bl_label = 'View Translator'
    bl_description = 'Capture this camera/view for G depth movement, replacing the previous source immediately'
    toggle: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'},
                         description='Toggle from the sidebar instead of capturing a new source')

    @classmethod
    def poll(cls, context):
        from .move_along_view import _active
        return (_active is None and context.area and context.area.type == 'VIEW_3D'
                and context.mode in {'OBJECT', 'EDIT_MESH'} and project_active(context))

    def execute(self, context):
        global _session
        if self.toggle and enabled(context):
            stop()
            return {'FINISHED'}
        region = context.region if context.region and context.region.type == 'WINDOW' else None
        if region is None:
            regions = [r for r in context.area.regions if r.type == 'WINDOW']
            # In Quad View the sidebar belongs to the main (last) view region.
            region = regions[-1] if regions else None
        if region is None:
            return {'CANCELLED'}
        try:
            projection = snapshot(context, context.area, region)
        except (ValueError, RuntimeError, ReferenceError) as error:
            self.report({'WARNING'}, _ir_iface(str(error)))
            return {'CANCELLED'}
        _session = dict(window=context.window, workspace=context.workspace, scene=context.scene,
                        area=context.area.as_pointer(), region=region.as_pointer(), projection=projection)
        redraw()
        return {'FINISHED'}


class IC_OT_view_translator_disable(bpy.types.Operator):
    bl_idname = DISABLE
    bl_label = 'Disable View Translator'
    bl_description = 'Turn off View Translator and restore normal G movement'

    @classmethod
    def poll(cls, context):
        from .move_along_view import _active
        return (_active is None and context.area and context.area.type == 'VIEW_3D'
                and context.mode in {'OBJECT', 'EDIT_MESH'} and enabled(context))

    def execute(self, context):
        stop()
        return {'FINISHED'}


def draw_panel(layout):
    context = bpy.context
    row = layout.row()
    row.operator(TOGGLE, text=_ir_iface('Translating View...' if enabled(context) else 'View Translator'),
                 icon='ORIENTATION_VIEW', depress=enabled(context)).toggle = True
    layout.prop(context.scene, 'ic_translator_highlight', text='Highlight Source View')


def border_points(context):
    projection = captured(context)
    if not projection or not context.scene.ic_translator_highlight or projection['camera'] is None:
        return None
    area, region = context.area, context.region
    if not area or area.type != 'VIEW_3D' or not region or region.type != 'WINDOW':
        return None
    view = context.region_data
    if not view or view.view_perspective != 'CAMERA':
        return None
    space = area.spaces.active
    camera = space.camera if space.use_local_camera else context.scene.camera
    if not camera or camera.type != 'CAMERA' or camera != projection['camera']:
        return None
    # The border identifies the chosen CAMERA, not an exact frozen transform.
    # Its movement rays remain captured independently of this display indicator.
    evaluated = camera.evaluated_get(context.evaluated_depsgraph_get())
    corners = [location_3d_to_region_2d(region, view, evaluated.matrix_world @ point)
               for point in evaluated.data.view_frame(scene=context.scene)]
    return None if any(point is None for point in corners) else corners


def draw_border():
    points = border_points(bpy.context)
    if not points:
        return
    # Triangle strips give a consistent border thickness on all GPU backends.
    vertices = []
    width = 2 * (bpy.context.preferences.system.ui_scale or 1)
    for a, b in zip(points, points[1:] + points[:1]):
        delta = b-a
        if delta.length < 1e-6:
            continue
        normal = type(delta)((-delta.y, delta.x)).normalized() * width * .5
        vertices.extend((a-normal, b-normal, b+normal, a-normal, b+normal, a+normal))
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    batch = batch_for_shader(shader, 'TRIS', {'pos': vertices})
    blend, depth = gpu.state.blend_get(), gpu.state.depth_test_get()
    try:
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('NONE')
        shader.bind()
        shader.uniform_float('color', (.15, 1.0, .3, .95))
        batch.draw(shader)
    finally:
        gpu.state.blend_set(blend)
        gpu.state.depth_test_set(depth)


def ctrl_w_conflict(configs, shift=False):
    """Check effective user bindings as well as defaults and other add-ons."""
    for config in configs:
        if not config:
            continue
        for keymap in config.keymaps:
            if keymap.is_modal or keymap.name not in _relevant:
                continue
            for item in keymap.keymap_items:
                if not item.active or item.idname in {TOGGLE, DISABLE, MOVE} or item.type != 'W':
                    continue
                if item.any or (item.ctrl in {True, 1, -1} and item.shift in {int(shift), -1}
                                and item.alt in {False, 0, -1} and item.oskey in {False, 0, -1}):
                    return f'{keymap.name}: {item.name or item.idname}'
    return ''


def install_keymaps():
    global _conflict, _disable_conflict
    wm = bpy.context.window_manager
    if not wm or not wm.keyconfigs.addon:
        return None
    if _keymaps:
        return None
    if not bpy.app.background and not wm.keyconfigs.user.keymaps.get('Window'):
        return .5  # Wait for startup/user keymaps before deciding the key is free.
    _conflict = ctrl_w_conflict((wm.keyconfigs.user, wm.keyconfigs.active, wm.keyconfigs.addon))
    _disable_conflict = ctrl_w_conflict((wm.keyconfigs.user, wm.keyconfigs.active, wm.keyconfigs.addon), shift=True)
    keymap = wm.keyconfigs.addon.keymaps.new(name='3D View', space_type='VIEW_3D')
    # Keep an unassigned entry so users can choose a shortcut even after a conflict.
    item = keymap.keymap_items.new(TOGGLE, 'NONE' if _conflict else 'W', 'PRESS', ctrl=not bool(_conflict))
    item.properties.toggle = False
    _keymaps.append((keymap, item))
    item = keymap.keymap_items.new(DISABLE, 'NONE' if _disable_conflict else 'W', 'PRESS',
                                   ctrl=not bool(_disable_conflict), shift=not bool(_disable_conflict))
    _keymaps.append((keymap, item))
    for name in ('Object Mode', 'Mesh'):
        keymap = wm.keyconfigs.addon.keymaps.new(name=name, space_type='EMPTY')
        item = keymap.keymap_items.new(MOVE, 'G', 'PRESS', head=True)
        _keymaps.append((keymap, item))


def draw_preferences(layout, context):
    import rna_keymap_ui
    layout.separator()
    layout.label(text='View Translator Shortcuts')
    config = context.window_manager.keyconfigs.user
    found = False
    if config:
        for keymap in config.keymaps:
            for item in keymap.keymap_items:
                if item.idname in {TOGGLE, DISABLE}:
                    column = layout.column()
                    column.context_pointer_set('keymap', keymap)
                    rna_keymap_ui.draw_kmi([], config, keymap, item, column, 0)
                    found = True
    if not found:
        layout.label(text='Shortcut settings will appear after keymaps finish loading.')
    if _conflict:
        layout.label(text='Ctrl + W was already assigned; no default shortcut was added.', icon='INFO')
    if _disable_conflict:
        layout.label(text='Ctrl + Shift + W was already assigned; disable shortcut left unassigned.', icon='INFO')
    layout.label(text='Capture a new source with View Translator; use Disable View Translator to stop.')
    layout.label(text='Enable the tool, then use G in Object Mode or mesh Edit Mode.')


def register():
    global _handler
    bpy.utils.register_class(IC_OT_view_translator)
    bpy.utils.register_class(IC_OT_view_translator_disable)
    bpy.types.Scene.ic_translator_highlight = BoolProperty(name='Highlight Source View', default=True,
        description='Outline the source camera frame in green while View Translator is enabled',
        update=lambda self, context: redraw())
    _handler = bpy.types.SpaceView3D.draw_handler_add(draw_border, (), 'WINDOW', 'POST_PIXEL')
    bpy.app.handlers.load_pre.append(before_load)
    bpy.app.timers.register(tick, first_interval=.5, persistent=True)
    bpy.app.timers.register(install_keymaps, first_interval=.5)


def unregister():
    global _handler, _conflict, _disable_conflict
    stop()
    for callback in (tick, install_keymaps):
        if bpy.app.timers.is_registered(callback):
            bpy.app.timers.unregister(callback)
    if before_load in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(before_load)
    for keymap, item in _keymaps:
        keymap.keymap_items.remove(item)
    _keymaps.clear()
    if _handler is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handler, 'WINDOW')
        _handler = None
    del bpy.types.Scene.ic_translator_highlight
    bpy.utils.unregister_class(IC_OT_view_translator)
    bpy.utils.unregister_class(IC_OT_view_translator_disable)
    _conflict = ''
    _disable_conflict = ''
