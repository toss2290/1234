"""Conservative lens-refinement fallback; never used by successful ordinary fits."""
import copy
import time
import numpy as np


def _fixed(project,ids):
    return {i['id'] for i in project['images'] if i['id'] in ids and i.get('lens_mode','KNOWN')!='KNOWN'}


def _mark(result):
    result['staged_lens_fallback']=True
    return result


def refine_addition(project,cancel,progress,initial,existing,staged=False):
    from .solver import _solve_once,ReconstructionError
    from .solve_limits import AttemptStalled
    unknown=_fixed(project,existing)
    eligible=any(i.get('lens_mode','KNOWN')!='KNOWN' for i in project['images'])
    saved=copy.deepcopy(initial)
    if not staged or not eligible:
        try:
            return _solve_once(project,cancel,progress,initial=initial),staged
        except (ReconstructionError,AttemptStalled):
            if cancel is not None and cancel.is_set():raise
            if not eligible:raise
    control=getattr(progress,'control',None)
    if control:control.checkpoint()
    if progress:progress('Stabilizing estimated lenses before adding the next image…')
    result=_solve_once(project,cancel,progress,initial=saved,
                       fixed_focals=unknown,focal_upper=40.)
    return _mark(result),True


def finish_staged(project,cancel,progress,initial):
    from .solver import _solve_once,ReconstructionError
    from .solve_limits import AttemptStalled
    working=copy.deepcopy(project)
    # Keep calibration in the solver's unit-baseline coordinate system until
    # final validation applies the requested scale/orientation exactly once.
    working['scale']={'enabled':False};working['axes']={'enabled':False}
    fixed=_fixed(working,{i['id'] for i in working['images']})
    best=_solve_once(working,cancel,progress,initial=initial,fixed_focals=fixed,focal_upper=40.)
    anchor,second=initial[2:]

    def state(result):
        poses={k:(np.array(c['world_to_camera']),-np.array(c['world_to_camera'])@np.array(c['center'])) for k,c in result['cameras'].items()}
        cloud={k:np.array(v) for k,v in result['points'].items()}
        for im in working['images']:im['initial_focal_px']=result['cameras'][im['id']]['focal_px']
        return poses,cloud,anchor,second

    ids=[im['id'] for im in working['images'] if im['id'] in fixed]
    for start in range(0,len(ids),3):
        group=set(ids[start:start+3]);began=time.monotonic()
        def limited(message):
            if cancel is not None and cancel.is_set():raise ReconstructionError('Solve cancelled.')
            if time.monotonic()-began>2.:raise AttemptStalled('Keeping the last accepted lens refinement.')
            if progress:progress(message)
        # Do not expose SearchControl to the local optimizer; the outer callback
        # still checks cancellation and the total/attempt budgets on every call.
        try:
            trial=_solve_once(working,cancel,limited,initial=state(best),fixed_focals=fixed-group,focal_upper=40.)
            if len(trial['points'])>=len(best['points']) and trial['rms_px']<=best['rms_px']:
                best=trial
        except (ReconstructionError,AttemptStalled):
            if cancel is not None and cancel.is_set():raise
    initial=state(best)
    final=copy.deepcopy(project)
    for im in final['images']:im['initial_focal_px']=best['cameras'][im['id']]['focal_px']
    return _mark(_solve_once(final,cancel,progress,initial=initial,fixed_focals=fixed,focal_upper=40.))
