"""Remove project helpers while retaining modeling work in the same scene."""
from .i18n import iface as _ir_iface
import bpy


def targets(scene):
    from .projects import mode
    if mode(scene)=='PERSPECTIVE':
        cameras={v.camera for v in scene.ic_match_views if v.camera}
        cameras.update(o for o in scene.objects if o.type=='CAMERA' and o.get('ic_perspective_camera'))
        return {o for o in cameras if o in scene.objects[:] and o.type=='CAMERA'}
    session=scene.image_reconstruction.session_id
    return {o for o in scene.objects if session and o.get('ir_session')==session and
            ((o.type=='CAMERA' and o.get('ir_image_id')) or (o.type=='EMPTY' and o.get('ir_point_id')))}


def cleanup(scene):
    doomed=targets(scene)
    if any(len(obj.users_scene)>1 for obj in doomed):
        raise ValueError('A generated helper is shared with another scene. Make it independent before cleanup.')
    for layer in scene.view_layers:layer.update()
    kept={obj:obj.matrix_world.copy() for obj in scene.objects if obj not in doomed}
    # Detach modeled children before removing their helper parents.
    for obj in kept:
        if obj.parent in doomed:obj.parent=None
    for marker in list(scene.timeline_markers):
        if marker.camera in doomed:scene.timeline_markers.remove(marker)
    for obj in doomed:
        data=obj.data
        bpy.data.objects.remove(obj,do_unlink=True)
        if isinstance(data,bpy.types.Camera) and data.users==0:bpy.data.cameras.remove(data)
    def depth(obj):
        count=0
        while obj.parent:count+=1;obj=obj.parent
        return count
    for obj in sorted(kept,key=depth):
        obj.matrix_world=kept[obj]
        if obj.get('ic_perspective_guide'):
            obj.hide_select=False
            for key in list(obj.keys()):
                if key.startswith(('ic_guide_','ic_floor_','ic_match_')) or key=='ic_perspective_guide':del obj[key]
    session=scene.image_reconstruction.session_id
    for collection in list(scene.collection.children_recursive):
        if session and collection.get('ir_session')==session:
            for key in list(collection.keys()):
                if key.startswith('ir_'):del collection[key]
            if not collection.objects and not collection.children and collection.users==1:
                bpy.data.collections.remove(collection)
    # Reset addon settings without changing the scene, objects or source files.
    for name in ('image_reconstruction','image_construction_match','image_construction_fine','ic_match_views','ic_match_index','ic_match_loaded'):
        scene.property_unset(name)
    for key in ('ir_project','ir_project_closed','ir_project_mode','ic_match_timeline','ir_project_choice','ic_export_contents'):
        if key in scene:del scene[key]
    for layer in scene.view_layers:layer.update()


class IC_OT_project_cleanup(bpy.types.Operator):
    bl_idname='image_construction.project_cleanup'
    bl_label='Remove Image Construction Setup'
    bl_description='Remove generated cameras, markers and project settings while keeping modeled objects'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,c):
        from .projects import is_active
        from .project_transfer import idle
        return is_active(c.scene) and idle() and c.mode=='OBJECT'
    def invoke(self,c,event):
        return c.window_manager.invoke_props_dialog(self,width=550,confirm_text='Remove Setup',title='Remove Image Construction Setup?')
    def draw(self,c):
        from .projects import mode
        layout=self.layout
        layout.label(text='This removes the setup from the current project scene.',icon='ERROR')
        layout.separator()
        if mode(c.scene)=='PERSPECTIVE':
            layout.label(text='Removes generated cameras, their timeline markers,')
            layout.label(text='reference-image entries, guidelines and project settings.')
        else:
            layout.label(text='Removes generated cameras, reconstruction markers,')
            layout.label(text='their timeline markers, reference-image entries and settings.')
        layout.separator()
        layout.label(text='Keeps objects you added or modeled and their materials.')
        if mode(c.scene)=='PERSPECTIVE':
            layout.label(text='Keeps the imported guide mesh, including your edits.')
        layout.label(text='Original image files on disk are not deleted.')
        layout.label(text='Export the project first if you want to reuse its setup.')
    def execute(self,c):
        # Validate shared helper ownership before any edits.
        if any(len(o.users_scene)>1 for o in targets(c.scene)):
            self.report({'ERROR'},_ir_iface('A generated helper is shared with another scene. Make it independent before cleanup.'));return {'CANCELLED'}
        cleanup(c.scene)
        for window in c.window_manager.windows:
            if window.scene==c.scene:
                for area in window.screen.areas:area.tag_redraw()
        self.report({'INFO'},_ir_iface('Image Construction setup removed. Modeling objects kept.'))
        return {'FINISHED'}


def draw(layout,scene):
    layout.separator()
    box=layout.box();settings=scene.image_construction_fine
    box.prop(settings,'open_cleanup',text='Project Cleanup',icon='TRIA_DOWN' if settings.open_cleanup else 'TRIA_RIGHT',emboss=False)
    if settings.open_cleanup:
        row=box.row();row.alert=True;row.operator_context='INVOKE_DEFAULT'
        row.operator('image_construction.project_cleanup',icon='TRASH')


def register():bpy.utils.register_class(IC_OT_project_cleanup)
def unregister():bpy.utils.unregister_class(IC_OT_project_cleanup)
