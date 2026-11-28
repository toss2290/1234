"""Temporarily hide viewport helpers without hiding marker empties or meshes."""
import bpy
from bpy.props import EnumProperty, IntProperty

_saved = {}
_cameras = {}
_keymaps = []
_overlay_fields = ('show_floor', 'show_ortho_grid', 'show_axis_x', 'show_axis_y', 'show_axis_z')


def restore(key):
    space, values, cameras = _saved.pop(key)
    try:
        for name, value in zip(_overlay_fields, values):
            setattr(space.overlay, name, value)
        space.show_object_viewport_camera = cameras
    except ReferenceError:
        pass  # The user closed this viewport.


def restore_camera(key):
    obj, scene, layer_name, hidden = _cameras.pop(key)
    try:
        layer = scene.view_layers.get(layer_name)
        if layer and obj.name in layer.objects:
            obj.hide_set(hidden, view_layer=layer)
    except (ReferenceError, RuntimeError):
        pass


def refresh():
    wanted = set()
    layers = {}
    for window in bpy.context.window_manager.windows:
        mode = window.scene.ic_viewport_clutter
        enabled = mode != 'NONE'
        hide_cameras = mode in {'ALL', 'CAMERAS'}
        hide_floor = mode in {'ALL', 'FLOOR'}
        layer = window.view_layer
        record = layers.setdefault(layer.as_pointer(), [layer, set(), False, False, window.scene])
        record[2] |= hide_cameras
        record[3] |= not hide_cameras
        for area in window.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            space = area.spaces.active
            key = space.as_pointer()
            if space.region_3d and (space.region_3d.view_perspective == 'CAMERA' or space.region_quadviews):
                camera = space.camera if space.use_local_camera else window.scene.camera
                if camera:
                    record[1].add(camera.as_pointer())
            if enabled:
                wanted.add(key)
                if key not in _saved:
                    _saved[key] = (space, tuple(getattr(space.overlay, n) for n in _overlay_fields),
                                   space.show_object_viewport_camera)
                for name, original in zip(_overlay_fields, _saved[key][1]):
                    setattr(space.overlay, name, False if hide_floor else original)
                # The type filter also suppresses the viewing camera's background.
                # Keep it enabled and hide unused camera objects individually.
                space.show_object_viewport_camera = True if hide_cameras else _saved[key][2]
                area.tag_redraw()
    for key in list(_saved):
        if key not in wanted:
            restore(key)
    wanted_cameras = set()
    for layer, viewing, enabled, shared_visible, scene in layers.values():
        if not enabled or shared_visible:
            continue
        for obj in layer.objects:
            if obj.type != 'CAMERA':
                continue
            key = (layer.as_pointer(), obj.as_pointer())
            wanted_cameras.add(key)
            if key not in _cameras:
                _cameras[key] = (obj, scene, layer.name, obj.hide_get(view_layer=layer))
            hidden = obj.as_pointer() not in viewing
            if obj.hide_get(view_layer=layer) != hidden:
                obj.hide_set(hidden, view_layer=layer)
    for key in list(_cameras):
        if key not in wanted_cameras:
            restore_camera(key)
    return .25


def changed(self, context):
    refresh()
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


@bpy.app.handlers.persistent
def clear(*args):
    for key in list(_cameras):
        restore_camera(key)
    for key in list(_saved):
        restore(key)


@bpy.app.handlers.persistent
def before_save(*args):
    # Save normal visibility, not temporary hidden helpers.
    clear()



def sync_now():
    """Finish visibility updates before a navigation operator returns to drawing."""
    refresh()
    for window in bpy.context.window_manager.windows:
        if window.scene.ic_viewport_clutter in {'ALL', 'CAMERAS'}:
            window.view_layer.update()


def queued_refresh():
    sync_now()
    return None


@bpy.app.handlers.persistent
def frame_changed(*args):
    # Never mutate object visibility inside frame evaluation (including scene
    # switches). Queue at the next event-loop opportunity, not the .25s fallback.
    if any(w.scene.ic_viewport_clutter in {'ALL', 'CAMERAS'}
           for w in bpy.context.window_manager.windows):
        if not bpy.app.timers.is_registered(queued_refresh):
            bpy.app.timers.register(queued_refresh, first_interval=0)


class IC_OT_clutter_frame(bpy.types.Operator):
    bl_idname = 'image_construction.clutter_frame'
    bl_label = 'Next / Previous Frame'
    delta: IntProperty(default=1)

    @classmethod
    def poll(cls, context):
        return (context.area and context.area.type == 'VIEW_3D'
                and context.scene.ic_viewport_clutter in {'ALL', 'CAMERAS'})

    def execute(self, context):
        scene = context.scene
        # Finish frame evaluation and camera visibility before the first redraw.
        result = bpy.ops.screen.frame_offset(delta=self.delta)
        scene.frame_set(scene.frame_current)
        sync_now()
        from . import camera_link
        camera_link.tick()
        sync_now()
        return result


def register():
    bpy.types.Scene.ic_viewport_clutter = EnumProperty(
        name='Hide Viewport Clutter', default='NONE', options={'SKIP_SAVE'},
        items=[('NONE', 'None (Default)', 'Restore the previous grid, axes and camera visibility'),
               ('ALL', 'All (Markers Left)', 'Hide floor grid, world axes and unused camera outlines; retain markers, reference images and meshes'),
               ('CAMERAS', 'Cameras Only', 'Hide unused camera outlines while preserving cameras needed for visible reference images'),
               ('FLOOR', 'Floor Only', 'Hide the floor grid and world axis lines')],
        update=changed)
    bpy.utils.register_class(IC_OT_clutter_frame)
    config = bpy.context.window_manager.keyconfigs.addon
    if config:
        km = config.keymaps.new(name='Frames', space_type='EMPTY')
        for key, delta in [('LEFT_ARROW', -1), ('RIGHT_ARROW', 1)]:
            item = km.keymap_items.new(IC_OT_clutter_frame.bl_idname, key, 'PRESS', head=True)
            item.properties.delta = delta
            _keymaps.append((km, item))
    bpy.app.handlers.frame_change_post.append(frame_changed)
    bpy.app.timers.register(refresh, first_interval=.25, persistent=True)
    bpy.app.handlers.load_pre.append(clear)
    bpy.app.handlers.save_pre.append(before_save)


def unregister():
    bpy.app.handlers.frame_change_post.remove(frame_changed)
    for km, item in _keymaps:
        km.keymap_items.remove(item)
    _keymaps.clear()
    bpy.utils.unregister_class(IC_OT_clutter_frame)
    if bpy.app.timers.is_registered(queued_refresh):
        bpy.app.timers.unregister(queued_refresh)
    if bpy.app.timers.is_registered(refresh):
        bpy.app.timers.unregister(refresh)
    clear()
    bpy.app.handlers.load_pre.remove(clear)
    bpy.app.handlers.save_pre.remove(before_save)
    del bpy.types.Scene.ic_viewport_clutter
