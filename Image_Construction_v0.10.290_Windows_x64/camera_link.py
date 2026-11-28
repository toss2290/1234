"""Keep reconstruction image editors and existing camera views in sync."""
import bpy

_seen={}
_reverse=False


def views(scene):
    for window in bpy.context.window_manager.windows:
        if window.scene!=scene:continue
        for area in window.screen.areas:
            if area.type!='VIEW_3D':continue
            space=area.spaces.active
            regions=list(space.region_quadviews) or [space.region_3d]
            if any(r and r.view_perspective=='CAMERA' for r in regions):
                yield window,area,space


def snapshot(scene):
    from .project_views import follows_editor,group
    result={area.as_pointer():(space.camera if space.use_local_camera else scene.camera)
            for window,area,space in views(scene) if follows_editor(window.screen,area)}
    from .projects import mode
    if mode(scene)=='PERSPECTIVE' or any(w.scene==scene and (state:=group(w.screen)) and state.get('sync',state['root']) for w in bpy.context.window_manager.windows):result[0]=scene.camera
    return result


def remember(scene):
    _seen[scene.as_pointer()]={key:camera.as_pointer() if camera else 0 for key,camera in snapshot(scene).items()}
    if getattr(scene,'ic_viewport_clutter','NONE') in {'ALL','CAMERAS'}:
        from .viewport_clutter import sync_now
        sync_now()


def align_frame(scene,camera):
    if _reverse:return
    from .projects import mode
    if mode(scene)=='PERSPECTIVE':
        import json
        names={r['name'] for r in json.loads(scene.get('ic_match_timeline','[]'))}
    else:names={name for c in bpy.data.collections if c.get('ir_session')==scene.image_reconstruction.session_id
           for name in c.get('ir_timeline_markers',[])}
    marker=next((m for m in scene.timeline_markers if m.name in names and m.camera==camera),None)
    if marker and scene.frame_current!=marker.frame:scene.frame_set(marker.frame)


def tick():
    global _reverse
    from .addon import _jobs,current_solution
    from .image_canvas import progress
    from .projects import is_active,mode
    if progress() or any(j['thread'].is_alive() for j in _jobs):return .1
    live=set()
    for window in bpy.context.window_manager.windows:
        scene=window.scene;key=scene.as_pointer()
        if key in live:continue
        live.add(key)
        if not is_active(scene):continue
        current=snapshot(scene)
        previous=_seen.get(key)
        remember(scene)
        if previous is None:continue
        changed=[camera for pointer,camera in current.items()
                 if camera and previous.get(pointer)!=camera.as_pointer()]
        if not changed:continue
        if mode(scene)=='PERSPECTIVE':
            camera=changed[-1]
            index=next((i for i,v in enumerate(scene.ic_match_views) if v.camera==camera),None)
            if index is not None and scene.ic_match_index!=index:
                _reverse=True
                try:
                    with bpy.context.temp_override(window=window):scene.ic_match_index=index
                finally:_reverse=False
                remember(scene)
            continue
        s=scene.image_reconstruction;camera=changed[-1]
        if camera.get('ir_session')!=s.session_id:continue
        result=current_solution(s)
        if not result or camera.get('ir_fingerprint')!=result['fingerprint']:continue
        index=next((i for i,e in enumerate(s.images) if e.uid==camera.get('ir_image_id')),None)
        if index is None or s.image_index==index:continue
        _reverse=True
        try:
            with bpy.context.temp_override(window=window):s.image_index=index
        finally:_reverse=False
        remember(scene)
    for key in set(_seen)-live:_seen.pop(key,None)
    return .1


def register():
    _seen.clear()
    if not bpy.app.timers.is_registered(tick):bpy.app.timers.register(tick,first_interval=.1,persistent=True)


def unregister():
    if bpy.app.timers.is_registered(tick):bpy.app.timers.unregister(tick)
    _seen.clear()
