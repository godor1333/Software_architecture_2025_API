import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from threading import RLock
from typing import Protocol
from uuid import UUID
from pydantic import BaseModel, Field
from catboost import CatBoostClassifier
import pandas as pd

FEATURES = ['applications_24h','device_accounts_24h','phone_accounts_24h','identity_mismatch','contact_changed','account_age_days']
MODEL = Path(__file__).resolve().parents[1] / 'artifacts' / 'fraud.cbm'

class Application(BaseModel):
    application_id: UUID
    applications_24h: int = Field(ge=0, le=10000)
    device_accounts_24h: int = Field(ge=0, le=10000)
    phone_accounts_24h: int = Field(ge=0, le=10000)
    identity_mismatch: bool
    contact_changed: bool
    account_age_days: int = Field(ge=0, le=36500)
    def features(self):
        return {k:int(getattr(self,k)) for k in FEATURES}

class Decision(BaseModel):
    application_id: UUID
    status: str
    risk_score: float | None = None
    reasons: list[str]
    model_version: str = 'synthetic-v1'

class RiskStrategy(ABC):
    @abstractmethod
    def score(self, features): ...

class CatBoostStrategy(RiskStrategy):
    def __init__(self):
        self.model = CatBoostClassifier(); self.model.load_model(str(MODEL))
    def score(self, features):
        return float(self.model.predict_proba(pd.DataFrame([features], columns=FEATURES))[0,1])

class Rule(ABC):
    def __init__(self, successor=None): self.successor = successor
    @abstractmethod
    def check(self, f): ...
    def run(self, f):
        reason = self.check(f)
        return ([reason] if reason else []) + (self.successor.run(f) if self.successor else [])

class IdentityRule(Rule):
    def check(self,f): return 'identity_mismatch' if f['identity_mismatch'] else None
class LinkRule(Rule):
    def check(self,f): return 'shared_device_and_phone' if f['device_accounts_24h']>=4 and f['phone_accounts_24h']>=3 else None
class BurstRule(Rule):
    def check(self,f): return 'application_burst' if f['applications_24h']>=6 else None

class CircuitOpen(RuntimeError): pass
class CircuitBreaker:
    def __init__(self, limit=3, cooldown=30, clock=monotonic):
        self.limit=limit; self.cooldown=cooldown; self.clock=clock; self.failures=0; self.opened=None; self.lock=RLock()
    def call(self, operation):
        with self.lock:
            if self.opened is not None and self.clock()-self.opened<self.cooldown: raise CircuitOpen('circuit open')
            try:
                value=operation(); self.failures=0; self.opened=None; return value
            except Exception:
                self.failures+=1
                if self.failures>=self.limit: self.opened=self.clock()
                raise

class FeatureService:
    # Input is a trusted, pre-aggregated snapshot; cache is optional.
    def __init__(self, cache=None): self.cache=cache; self.breaker=CircuitBreaker()
    def get(self, application):
        f=application.features()
        if self.cache:
            try: self.breaker.call(lambda:self.cache.put(str(application.application_id),f))
            except Exception: pass
        return f

class Engine:
    def __init__(self, strategy=None, feature_service=None):
        self.strategy=strategy or CatBoostStrategy(); self.features=feature_service or FeatureService()
        self.rules=IdentityRule(LinkRule(BurstRule()))
        self.threshold=json.loads((MODEL.parent/'metrics.json').read_text())['threshold']
    def evaluate(self,a):
        f=self.features.get(a); reasons=self.rules.run(f)
        try: score=self.strategy.score(f)
        except Exception: return Decision(application_id=a.application_id,status='REVIEW',reasons=reasons+['model_unavailable'])
        if score>=self.threshold: reasons.append('ml_risk_threshold')
        return Decision(application_id=a.application_id,status='REVIEW' if reasons else 'NO_FLAG',risk_score=score,reasons=reasons)

class Repository(Protocol):
    def get(self, application_id): ...
    def save(self, application, decision): ...
    def recent(self): ...

class Conflict(Exception): pass
class MemoryRepository:
    def __init__(self): self.data={}; self.lock=RLock()
    def get(self, application_id):
        with self.lock: return self.data.get(str(application_id))
    def save(self, application, decision):
        with self.lock:
            old=self.get(application.application_id)
            if old and old[0]!=application: raise Conflict('application_id already used')
            if not old: self.data[str(application.application_id)]=(application,decision)
            return self.data[str(application.application_id)][1]
    def recent(self):
        with self.lock: return [d for a,d in self.data.values()][-100:][::-1]

class Processor:
    def __init__(self, repo, engine): self.repo=repo; self.engine=engine
    def process(self,a):
        old=self.repo.get(a.application_id)
        if old:
            if old[0]!=a: raise Conflict('application_id already used')
            return old[1]
        return self.repo.save(a,self.engine.evaluate(a))
