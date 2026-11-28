"""Main-thread bridge for temporary phone import sessions."""
from .i18n import iface as _ir_iface
import queue, time, uuid, threading
from pathlib import Path
import bpy
from bpy.props import StringProperty
from .phone_server import Session

_session=None
_scene=None
_previews=None
_qr_url=''
_helper=None
SERVICE_URL='https://image-construction-phone.megbenyoalbert.workers.dev'

class IRPhonePreferences(bpy.types.AddonPreferences):
    bl_idname=__package__
    service_url:StringProperty(name='Phone Connection Service',description='HTTPS address of the deployed phone service; blank uses same Wi-Fi only')
    pairing_secret:StringProperty(name='Private Prototype Key',subtype='PASSWORD',description='Private session-creation key configured on your connection service')
    def draw(self,context):
        self.layout.label(text='Import From Phone/Device is ready to use.')
        self.layout.label(text='No account or connection settings required.')
        from .view_translator import draw_preferences
        draw_preferences(self.layout,context)

@bpy.app.handlers.persistent
def stop(_=None):
    global _session,_scene,_qr_url,_helper
    if _session:_session.close()
    _session=None;_scene=None
    _qr_url=''
    if _previews:_previews.clear()
    if _helper:
        from .device_helper import close
        threading.Thread(target=close,args=(_helper,),daemon=True).start();_helper=None
    wm=bpy.context.window_manager
    if wm:
        for window in wm.windows:
            if window.screen:
                for area in window.screen.areas:area.tag_redraw()

def tick():
    global _qr_url
    session=_session
    if not session:return None
    if session.finish_at and time.monotonic()>=session.finish_at:
        stop();return None
    if _helper and _helper.poll() is not None:
        session.message='Connection helper stopped. End this session and try again.'
    if time.monotonic()-session.activity>1800:
        stop();return None
    if not any(scene==_scene for scene in bpy.data.scenes):stop();return None
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:area.tag_redraw()
    if _previews is not None and session.phone_url and session.phone_url!=_qr_url:
        import segno
        path=session.folder/'pairing.png'
        segno.make(session.phone_url,micro=False).save(str(path),scale=6)
        _previews.clear();_previews.load('phone',str(path),'IMAGE');_qr_url=session.phone_url
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:area.tag_redraw()
    from .addon import _jobs
    from .image_canvas import progress
    from .projects import mode
    if bpy.context.scene!=_scene or mode(_scene)!=session.target_mode:
        session.message='Return to the receiving project to import queued images'
        return .5
    if progress() or any(j['thread'].is_alive() for j in _jobs):return .5
    try:path,digest=session.queue.get_nowait()
    except queue.Empty:return .5
    receipt=session.receipts[digest]
    try:
        if session.target_mode=='PERSPECTIVE':
            result=bpy.ops.image_construction.match_import('EXEC_DEFAULT',filepath=str(path))
            if 'FINISHED' not in result:raise ValueError('Blender could not import this image')
            _scene.image_construction_match.image.pack()
        else:
            s=_scene.image_reconstruction
            if len(s.images)>=24:raise ValueError('Project limit of 24 images reached')
            before=len(s.images)
            result=bpy.ops.image_reconstruction.import_photos('EXEC_DEFAULT',filepath=str(path))
            if 'FINISHED' not in result or len(s.images)!=before+1:raise ValueError('Blender could not import this image')
            s.images[-1].image.pack()
        receipt['status']='imported';session.message=f'Imported {path.name}'
    except Exception as exc:
        receipt['status']='error';receipt['error']=str(exc);session.message=str(exc)
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:area.tag_redraw()
    return .5

class IR_OT_phone_start(bpy.types.Operator):
    bl_idname='image_reconstruction.phone_start'
    bl_label='Import From Phone/Device'
    bl_description='Open a temporary QR session to send selected phone images into this project'
    @classmethod
    def poll(cls,context):
        from .projects import mode
        return context.scene and mode(context.scene) in {'RECONSTRUCTION','PERSPECTIVE'}
    def execute(self,context):
        global _session,_scene,_helper
        if _session:return {'FINISHED'}
        try:
            folder=Path(bpy.utils.user_resource('DATAFILES',path='image_construction/phone',create=True))/uuid.uuid4().hex
            from .projects import mode
            _session=Session(folder,Path(__file__).parent/'phone_web',remote=True,target_mode=mode(context.scene))
            _session.service_url=SERVICE_URL
            _scene=context.scene
            if not bpy.app.timers.is_registered(tick):bpy.app.timers.register(tick,first_interval=.5)
            from .device_helper import launch
            _helper=launch(_session.desktop_url,folder)
        except Exception as exc:
            stop();self.report({'ERROR'},_ir_iface(str(exc)));return {'CANCELLED'}
        return {'FINISHED'}

class IR_OT_phone_stop(bpy.types.Operator):
    bl_idname='image_reconstruction.phone_stop'
    bl_label='End Device Session'
    def execute(self,context):stop();return {'FINISHED'}

def draw(layout,context):
    layout.operator(IR_OT_phone_start.bl_idname,text='Import From Phone/Device',icon='URL')
    if _session:
        box=layout.box()
        from .addon import wrapped
        wrapped(box, _session.message, max(20, int(context.region.width / 8)))
        if _previews and 'phone' in _previews:box.template_icon(icon_value=_previews['phone'].icon_id,scale=12)
        box.label(text='Scan to send. Session closes after import.')
        box.operator(IR_OT_phone_stop.bl_idname,icon='CANCEL')

CLASSES=(IRPhonePreferences,IR_OT_phone_start,IR_OT_phone_stop)
def register():
    global _previews
    import bpy.utils.previews
    _previews=bpy.utils.previews.new()
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.app.handlers.load_pre.append(stop)
def unregister():
    global _previews
    stop()
    import bpy.utils.previews
    if _previews is not None:bpy.utils.previews.remove(_previews);_previews=None
    if bpy.app.timers.is_registered(tick):bpy.app.timers.unregister(tick)
    if stop in bpy.app.handlers.load_pre:bpy.app.handlers.load_pre.remove(stop)
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
