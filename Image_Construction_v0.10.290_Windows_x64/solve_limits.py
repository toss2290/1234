"""Cooperative solve budgets and resumable search bookkeeping (no Blender state)."""
import time


class SearchPaused(RuntimeError):
    def __init__(self,control,message=None):
        self.resume=control.snapshot()
        super().__init__(message or f'No solution found within the {control.limit:g}-second search budget. Previous result preserved. Continue Trying allows a longer search; this does not mean the images are unsolvable.')


class AttemptStalled(RuntimeError):
    pass


class SearchControl:
    def __init__(self,limit=600,resume=None,clock=None):
        self.clock=clock or time.monotonic
        self.limit=float(limit);self.started=self.clock()
        self.extended=bool(resume)
        self.initialization_error=(resume or {}).get('initialization_error')
        self.completed=set((resume or {}).get('completed',[]))
        self.deferred=set((resume or {}).get('deferred',[]))
        self.attempt=None;self.attempt_started=self.started
        self.count=0
        self.attempt_limit=90. if self.extended else 30.

    def snapshot(self):
        return dict(completed=sorted(self.completed),deferred=sorted(self.deferred),initialization_error=self.initialization_error)

    def begin(self,key):
        self.check(total_only=True)
        self.attempt=key;self.attempt_started=self.clock();self.count+=1

    def checkpoint(self):
        """Give an accepted improvement a fresh attempt budget."""
        self.attempt_started=self.clock()

    def check(self,total_only=False):
        now=self.clock()
        if now-self.started>=self.limit:raise SearchPaused(self)
        if not total_only and self.attempt and now-self.attempt_started>=self.attempt_limit:
            raise AttemptStalled("Starting group exceeded its search slice; trying another group.")

    def failed(self,exc):
        if self.attempt:
            if isinstance(exc,AttemptStalled):self.deferred.add(self.attempt)
            else:self.completed.add(self.attempt);self.deferred.discard(self.attempt)
        self.attempt=None

    def finished_search(self):
        if self.deferred:
            raise SearchPaused(self,'The short search found no solution. Slow or stalled starting groups were deferred. Continue Trying gives them more time; the previous result is preserved.')

    def refinement_callback(self,threshold,tick):
        history=[];start=self.clock()
        def callback(intermediate_result):
            tick('Refining cameras and 3D markers…')
            cost=float(intermediate_result.cost);history.append(cost)
            if len(history)>16:history.pop(0)
            if len(history)<16 or self.clock()-start<3:return
            improvement=(history[0]-cost)/max(abs(history[0]),1e-12)
            fun=intermediate_result.fun
            rms=float((sum(fun*fun)/max(1,len(fun)))**.5)
            if improvement<1e-5 and rms>threshold*2:
                raise AttemptStalled('Refinement stopped improving while image errors remained high; trying another starting group.')
        return callback
