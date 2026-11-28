"""Progressively relaxed calibration under one shared wall-clock budget."""
import copy
import math
import time

LEVELS=(3.,6.,12.,24.,48.)


def solve_progressive(project,cancel,progress,time_limit,resume,single):
    from .solver import validate,fingerprint,ReconstructionError
    from .orientation import calibration_fingerprint,geometry_fingerprint
    from .solve_limits import SearchPaused
    if not math.isfinite(time_limit) or time_limit<=0:
        raise ValueError('Solve time budget must be positive and finite.')
    validate(project)
    started=time.monotonic()
    state=copy.deepcopy(resume or {})
    searches=state.get('searches',{})
    exhausted=set(state.get('exhausted',[]))
    best=state.get('best');last_error=None
    total_images=sum(i.get('enabled',True) for i in project['images'])

    def check_cancel():
        if cancel is not None and cancel.is_set():
            raise ReconstructionError('Solve cancelled; previous result preserved.')

    def finish(result):
        # A level is an internal solver choice, not a user input edit.
        result['fingerprint']=fingerprint(project)
        result['calibration_fingerprint']=calibration_fingerprint(project)
        result['geometry_fingerprint']=geometry_fingerprint(project)
        if len(result['cameras'])<total_images and searches:
            saved=copy.deepcopy(result)
            saved.pop('search_resume',None);saved.pop('search_stop',None)
            result['search_resume']=dict(searches=searches,exhausted=sorted(exhausted),best=saved)
            result['search_stop']='time_limit'
        else:
            result.pop('search_resume',None);result.pop('search_stop',None)
        return result

    def pause():
        class Snapshot:
            limit=time_limit
            def snapshot(self):
                return dict(searches=searches,exhausted=sorted(exhausted))
        raise SearchPaused(Snapshot(),f'Progressive search paused after {time.monotonic()-started:.0f} seconds. Continue Trying gives unfinished attempts another ten minutes; previous result preserved.')

    for tolerance in LEVELS:
        check_cancel()
        key=str(tolerance)
        if key in exhausted:continue
        remaining=time_limit-(time.monotonic()-started)
        if remaining<=0:
            searches.setdefault(key,{})
            if best is not None:return finish(best)
            pause()
        trial=copy.deepcopy(project)
        trial['threshold']=tolerance

        def report(message):
            check_cancel()
            if progress:
                # Replace the inner clock while retaining its attempt/stage text.
                detail=message.split(' · ',1)[-1]
                progress(f'{int(time.monotonic()-started)}s / {int(time_limit)}s · {tolerance:g} px · '+detail)
        report('Starting calibration…')
        stage_resume=copy.deepcopy(searches.get(key))
        if best is not None and tolerance>=best.get('solve_tolerance_px',tolerance) and (stage_resume or {}).get('best_partial') is None:
            stage_resume=dict(stage_resume or {},best_partial=copy.deepcopy(best))
        pending_levels=sum(str(v) not in exhausted for v in LEVELS if v>=tolerance)
        stage_budget=remaining/max(1,pending_levels)
        try:
            result=single(trial,cancel,report,time_limit=stage_budget,resume=stage_resume)
        except SearchPaused as exc:
            check_cancel()
            searches[key]=exc.resume
            last_error=exc
            continue
        except ReconstructionError as exc:
            check_cancel()
            exhausted.add(key);searches.pop(key,None)
            last_error=exc
            continue
        check_cancel()
        pending=result.pop('search_resume',None)
        result.pop('search_stop',None)
        if pending is not None:searches[key]=pending
        else:
            exhausted.add(key);searches.pop(key,None)
        result['solve_tolerance_px']=tolerance
        if len(result['cameras'])==total_images:return finish(result)
        rank=lambda r:(len(r['cameras']),len(r['points']),-r['rms_px'])
        if best is None or rank(result)>rank(best):best=result
        # Keep valid partial geometry, but give relaxed levels a chance to add views.
    if best is not None:return finish(best)
    if searches:pause()
    if last_error is not None:raise last_error
    raise ReconstructionError('No remaining progressive attempts. Start a new solve to retry.')
