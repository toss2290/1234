"""Move objects or mesh vertices along a captured viewport's viewing rays."""
from .i18n import iface as _ir_iface
import math
import re
import bpy
import bmesh
import gpu
from mathutils import Vector
from gpu_extras.batch import batch_for_shader

_active = None


def source_basis(context, space, view):
    """Camera views follow the evaluated current camera, not a redraw cache."""
    if view.view_perspective == 'CAMERA':
        camera = space.camera if space.use_local_camera else context.scene.camera
        if camera is None or camera.type != 'CAMERA':
            raise ValueError('The source viewport has no active camera.')
        evaluated = camera.evaluated_get(context.evaluated_depsgraph_get())
        if evaluated.data.type not in {'PERSP', 'ORTHO'}:
            raise ValueError('View Translator requires a perspective or orthographic camera.')
        matrix = evaluated.matrix_world
        return (matrix.translation.copy(),
                (matrix.to_quaternion() @ Vector((0, 0, -1))).normalized(),
                evaluated.data.type == 'PERSP')
    inverse = view.view_matrix.inverted()
    return inverse.translation, -inverse.col[2].xyz, view.is_perspective


def ray_direction(point, eye, forward, perspective):
    delta = point - eye if perspective else forward.copy()
    if delta.length < 1e-8:
        raise ValueError('The selection is too close to the viewpoint.')
    return delta.normalized()


def capture(context):
    """Snapshot before changes, including parents, for exact cancel/undo."""
    records = []
    if context.mode == 'EDIT_MESH':
        objects = list(context.objects_in_mode_unique_data)
        for obj in objects:
            if obj.data.users > 1:
                raise ValueError('Make the edited mesh single-user before moving along a view.')
            matrix = obj.matrix_world.copy()
            inverse = matrix.inverted()  # Singular transforms cannot preserve a ray.
            mesh = bmesh.from_edit_mesh(obj.data)
            mesh.verts.index_update()
            counts = (len(mesh.verts), len(mesh.edges), len(mesh.faces))
            for vert in mesh.verts:
                if vert.select and not vert.hide:
                    records.append(dict(obj=obj, mesh_id=obj.data.as_pointer(), index=vert.index,
                                        counts=counts, original=vert.co.copy(),
                                        point=matrix @ vert.co, inverse=inverse))
    elif context.mode == 'OBJECT':
        objects = list(context.selected_editable_objects)
        def depth(obj):
            count = 0
            while obj.parent:
                count += 1
                obj = obj.parent
            return count
        for obj in sorted(objects, key=depth):
            if any(obj.lock_location) or obj.constraints or obj.rigid_body:
                raise ValueError('Select objects without location locks, constraints or rigid bodies.')
            if obj.animation_data and (obj.animation_data.action or obj.animation_data.drivers or obj.animation_data.nla_tracks):
                raise ValueError('Animated objects cannot be moved with this tool.')
            matrix = obj.matrix_world.copy()
            records.append(dict(obj=obj, original=matrix, point=matrix.translation.copy()))
    if not records:
        raise ValueError('Select objects or mesh vertices to move first.')
    return records


def apply(records, distance, restore=False):
    # No BMesh/BMVert wrapper escapes this call. Blender may retain completed
    # UNDO operators long after Edit Mode's BMesh has been replaced or freed.
    groups = {}
    for record in records:
        if 'index' in record:
            groups.setdefault(record['mesh_id'], []).append(record)
    live = {}
    # Validate all targets before changing any coordinates. External topology,
    # undo or mode changes must not restore coordinates onto unrelated vertices.
    for mesh_id, group in groups.items():
        obj = group[0]['obj']
        if obj.type != 'MESH' or obj.data.as_pointer() != mesh_id or not obj.data.is_editmode:
            raise RuntimeError('The edited mesh changed. Start a new View Translator move.')
        bm = bmesh.from_edit_mesh(obj.data)
        counts = (len(bm.verts), len(bm.edges), len(bm.faces))
        if counts != group[0]['counts']:
            raise RuntimeError('Mesh topology changed. Start a new View Translator move.')
        bm.verts.ensure_lookup_table()
        if any(r['index'] < 0 or r['index'] >= len(bm.verts) for r in group):
            raise RuntimeError('The vertex selection changed. Start a new View Translator move.')
        live[mesh_id] = bm
    for record in records:
        obj = record['obj']
        if 'index' in record:
            live[record['mesh_id']].verts[record['index']].co = (record['original'] if restore else
                record['inverse'] @ (record['point'] + record['direction'] * distance))
        else:
            matrix = record['original'].copy()
            if not restore:
                matrix.translation = record['point'] + record['direction'] * distance
            obj.matrix_world = matrix
            bpy.context.view_layer.update()
    for group in groups.values():
        bmesh.update_edit_mesh(group[0]['obj'].data, loop_triangles=False, destructive=False)


def draw_panel(layout):
    from .view_translator import draw_panel as draw
    draw(layout)



def redraw(window):
    for area in window.screen.areas:
        if area.type == 'VIEW_3D':
            area.tag_redraw()


class IC_OT_move_along_view(bpy.types.Operator):
    bl_idname = 'image_construction.move_along_view'
    bl_label = 'View Translator Move'
    bl_description = 'Move the selection in depth using the source viewport; Shift for precision, type a distance, Esc to cancel'
    bl_options = {'UNDO', 'BLOCKING'}

    @classmethod
    def poll(cls, context):
        from .view_translator import enabled, project_active
        if not enabled(context) or not project_active(context) or context.area.type != 'VIEW_3D':
            return False
        if _active is not None or context.mode not in {'OBJECT', 'EDIT_MESH'}:
            return False
        settings = getattr(context.scene, 'image_construction_match', None)
        if settings and settings.live_guiding:
            return False
        return bool(context.selected_editable_objects if context.mode == 'OBJECT' else context.objects_in_mode_unique_data)

    def invoke(self, context, event):
        global _active
        self.records = []
        self.window = context.window
        self.workspace = context.workspace
        self.scene = context.scene
        self.start_mode = context.mode
        self.frame = self.scene.frame_current
        self.picked = False
        self.handler = None
        self.distance = 0.0
        self.typed = ''
        self.numeric_valid = True
        self.minimum = -math.inf
        self.closed = False
        try:
            self.records = capture(context)
            _active = self
            self.window.cursor_modal_set('CROSSHAIR')
            from .view_translator import source
            selected = source(context)
            if selected is None:
                raise ValueError('Enable View Translator from the source viewport first.')
            self.start_source(context, *selected, event)
            context.window_manager.modal_handler_add(self)
        except Exception as error:
            self.finish(True)
            self.report({'WARNING'}, _ir_iface(str(error)))
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def status(self, text):
        self.workspace.status_text_set(text)

    def start_source(self, context, area, region, event):
        from .view_translator import captured
        projection = captured(context)
        if projection is None:
            raise ValueError('The source viewport is no longer available.')
        camera = projection['camera']
        if camera is not None and any(r['obj'] == camera for r in self.records):
            raise ValueError('The captured source camera cannot be moved by View Translator.')
        eye, forward, perspective = projection['eye'], projection['forward'], projection['perspective']
        for record in self.records:
            point = record['point']
            if perspective and (point-eye).dot(forward) <= 1e-6:
                raise ValueError('The selected points must be in front of the captured viewpoint.')
            record['direction'] = ray_direction(point, eye, forward, perspective)
        self.minimum = max(-(r['point']-eye).length * .999 for r in self.records) if perspective else -math.inf
        pivot = sum((r['point'] for r in self.records), Vector()) / len(self.records)
        depth = max((pivot-eye).dot(forward), 1e-8) if perspective else 1
        self.pixel_scale = max(projection['pixel_factor']*depth, 1e-8)
        self.source = region.as_pointer()
        self.extent = projection['extent']
        self.last_x = event.mouse_x
        self.picked = True
        self.handler = bpy.types.SpaceView3D.draw_handler_add(self.draw_paths, (), 'WINDOW', 'POST_VIEW')
        self.update_status()

    def update_status(self):
        value = self.typed if self.typed else f'{self.distance:.4g}'
        note = '' if self.numeric_valid else ' (enter a valid distance)'
        self.status(f'View Translator: {value}{note} | Right: away, Left: toward | Shift: precision | Type distance | Enter / Click: confirm | Esc: cancel')

    def parse_number(self):
        try:
            if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?:\s*(?:mm|cm|m|km|in|ft|\x27|\x22))?', self.typed.strip(), re.I):
                raise ValueError('Incomplete distance')
            scale = self.scene.unit_settings.scale_length or 1.0
            system = self.scene.unit_settings.system
            if system == 'NONE':
                value = float(self.typed)
            else:
                value = bpy.utils.units.to_value(system, 'LENGTH', self.typed) / scale
            if not math.isfinite(value):
                raise ValueError('Invalid number')
            self.distance = max(self.minimum, value)
            self.numeric_valid = True
            apply(self.records, self.distance)
        except (ValueError, TypeError):
            self.numeric_valid = False

    def modal(self, context, event):
        if self.closed:
            return {'CANCELLED'}
        try:
            if context.scene != self.scene or context.mode != self.start_mode or context.workspace != self.workspace or self.scene.frame_current != self.frame:
                self.finish(True)
                return {'CANCELLED'}
            if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
                self.finish(True)
                return {'CANCELLED'}
            if event.type in {'RET', 'NUMPAD_ENTER', 'LEFTMOUSE'} and event.value == 'PRESS':
                if self.numeric_valid:
                    self.finish(False)
                    return {'FINISHED'}
                return {'RUNNING_MODAL'}
            if event.type == 'MOUSEMOVE':
                delta = event.mouse_x - self.last_x
                self.last_x = event.mouse_x
                if not self.typed:
                    self.distance = max(self.minimum, self.distance + delta * self.pixel_scale * (.1 if event.shift else 1.0))
                    apply(self.records, self.distance)
            elif event.value == 'PRESS':
                char = getattr(event, 'ascii', '')
                if event.type == 'BACK_SPACE':
                    self.typed = self.typed[:-1]
                    if not self.typed:
                        self.numeric_valid = True
                    else:
                        self.parse_number()
                elif char and char in '0123456789.-+eEcmkiftuCMKIFTU\'" ':
                    self.typed += char
                    self.parse_number()
            self.update_status()
            redraw(self.window)
            return {'RUNNING_MODAL'}
        except Exception as error:
            self.finish(True)
            self.report({'WARNING'}, _ir_iface(str(error)))
            return {'CANCELLED'}

    def draw_paths(self):
        context = bpy.context
        from .view_translator import source_view_visible
        if self.closed or context.window != self.window or context.scene != self.scene or source_view_visible(context):
            return
        positions = []
        # Keep interactive drawing bounded on dense meshes, without limiting edits.
        stride = max(1, math.ceil(len(self.records)/256))
        extent = max(self.extent, abs(self.distance)*1.25)
        for record in self.records[::stride]:
            point, direction = record['point'], record['direction']
            positions.extend((point + direction * max(-extent, self.minimum), point + direction * extent))
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        batch = batch_for_shader(shader, 'LINES', {'pos': positions})
        blend, depth = gpu.state.blend_get(), gpu.state.depth_test_get()
        try:
            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE')
            shader.bind()
            shader.uniform_float('color', (.25, .8, 1, .55))
            batch.draw(shader)
        finally:
            gpu.state.blend_set(blend)
            gpu.state.depth_test_set(depth)

    def finish(self, restore):
        global _active
        if self.closed:
            return
        self.closed = True
        # Release the routing lock FIRST. A dead area/window or failed draw
        # cleanup must never leave G permanently falling through to normal move.
        if _active is self:
            _active = None
        records, self.records = self.records, []
        handler, self.handler = self.handler, None
        try:
            if restore:
                apply(records, 0, restore=True)
        except (ReferenceError, RuntimeError, ValueError, AttributeError):
            pass  # Mode/undo/topology changes invalidate the original target.
        finally:
            records.clear()
            # Each cleanup is independent; one invalid UI resource must not
            # prevent cursor/status/draw-handler cleanup of the others.
            callbacks = [lambda: self.workspace.status_text_set(None),
                         lambda: self.window.cursor_modal_restore(),
                         lambda: redraw(self.window)]
            if handler is not None:
                callbacks.insert(0, lambda: bpy.types.SpaceView3D.draw_handler_remove(handler, 'WINDOW'))
            for callback in callbacks:
                try:
                    callback()
                except (ReferenceError, RuntimeError, ValueError, AttributeError):
                    pass

    def cancel(self, context):
        self.finish(True)


@bpy.app.handlers.persistent
def before_history_change(*args):
    # History/file transitions replace edit data. Do not restore into the new
    # state; cancel the in-flight operator before Blender changes the data.
    if _active is not None:
        _active.finish(False)


def register():
    bpy.utils.register_class(IC_OT_move_along_view)
    for handlers in (bpy.app.handlers.undo_pre, bpy.app.handlers.redo_pre, bpy.app.handlers.load_pre):
        if before_history_change not in handlers: handlers.append(before_history_change)
    from . import view_translator
    view_translator.register()


def unregister():
    for handlers in (bpy.app.handlers.undo_pre, bpy.app.handlers.redo_pre, bpy.app.handlers.load_pre):
        if before_history_change in handlers: handlers.remove(before_history_change)
    if _active is not None:
        _active.finish(True)
    from . import view_translator
    view_translator.unregister()
    bpy.utils.unregister_class(IC_OT_move_along_view)
