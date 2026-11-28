"""Elapsed calibration time, excluding idle time between continuations."""
import time

def run_timed(operation, resume=None, clock=None):
    from .solve_limits import SearchPaused
    clock = clock or time.monotonic
    previous = max(0.0, float((resume or {}).get('solve_elapsed_seconds', 0.0)))
    started = clock()
    def elapsed():
        return previous + max(0.0, clock() - started)
    try:
        result = operation()
    except SearchPaused as exc:
        exc.resume['solve_elapsed_seconds'] = elapsed()
        raise
    result['solve_elapsed_seconds'] = elapsed()
    if result.get('search_resume') is not None:
        result['search_resume']['solve_elapsed_seconds'] = result['solve_elapsed_seconds']
    return result

def format_elapsed(seconds):
    seconds = max(0, int(float(seconds) + 0.5))
    minutes, seconds = divmod(seconds, 60)
    return f'{minutes}m {seconds:02d}s'
