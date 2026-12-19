from threading import Lock
from time import monotonic
class CircuitBreaker:
    def __init__(self,threshold=3,reset_seconds=10,clock=monotonic):
        self.threshold=threshold; self.reset_seconds=reset_seconds; self.clock=clock
        self.failures=0; self.opened=None; self.probe=False; self.lock=Lock()
    def call(self,fn):
        with self.lock:
            if self.opened is not None:
                if self.clock()-self.opened<self.reset_seconds or self.probe:
                    raise RuntimeError('Circuit open')
                self.probe=True
        try: result=fn()
        except Exception:
            with self.lock:
                self.failures+=1; self.probe=False
                if self.failures>=self.threshold: self.opened=self.clock()
            raise
        with self.lock:
            self.failures=0; self.opened=None; self.probe=False
        return result
