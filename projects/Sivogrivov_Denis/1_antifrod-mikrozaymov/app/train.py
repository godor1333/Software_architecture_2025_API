import json
from pathlib import Path
import numpy as np
import pandas as pd
from catboost import CatBoostClassifier
from sklearn.model_selection import train_test_split
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import roc_auc_score, average_precision_score, precision_score, recall_score, f1_score, confusion_matrix
from app.core import FEATURES, MODEL

def train():
    rng=np.random.default_rng(42); n=12000
    x=pd.DataFrame(dict(applications_24h=rng.poisson(1.7,n),device_accounts_24h=rng.poisson(1.1,n),phone_accounts_24h=rng.poisson(.7,n),identity_mismatch=rng.binomial(1,.06,n),contact_changed=rng.binomial(1,.17,n),account_age_days=rng.integers(0,730,n)))[FEATURES]
    logit=-4.1+.27*x.applications_24h+.24*x.device_accounts_24h+.20*x.phone_accounts_24h+1.9*x.identity_mismatch+.85*x.contact_changed+1.7*((x.device_accounts_24h>=3)&(x.phone_accounts_24h>=2))+1.1*((x.account_age_days<20)&(x.contact_changed==1))
    y=rng.binomial(1,1/(1+np.exp(-logit)))
    Xtr,Xte,ytr,yte=train_test_split(x,y,test_size=.25,stratify=y,random_state=42)
    Xtr,Xval,ytr,yval=train_test_split(Xtr,ytr,test_size=.2,stratify=ytr,random_state=42)
    baseline=make_pipeline(StandardScaler(),LogisticRegression(max_iter=1000,random_state=42)); baseline.fit(Xtr,ytr)
    model=CatBoostClassifier(iterations=180,depth=5,learning_rate=.07,random_seed=42,verbose=False,thread_count=2,allow_writing_files=False); model.fit(Xtr,ytr)
    val=model.predict_proba(Xval)[:,1]
    threshold=float(max(np.arange(.03,.51,.01),key=lambda t:f1_score(yval,val>=t,zero_division=0)))
    def metrics(p):
        pred=p>=threshold
        return dict(roc_auc=roc_auc_score(yte,p),pr_auc=average_precision_score(yte,p),precision=precision_score(yte,pred,zero_division=0),recall=recall_score(yte,pred),f1=f1_score(yte,pred),confusion_matrix=confusion_matrix(yte,pred).tolist())
    p=model.predict_proba(Xte)[:,1]
    rules=(Xte.identity_mismatch==1)|((Xte.device_accounts_24h>=4)&(Xte.phone_accounts_24h>=3))|(Xte.applications_24h>=6)
    result=dict(seed=42,n=n,train=len(Xtr),validation=len(Xval),test=len(Xte),test_positive=int(sum(yte)),fraud_rate=float(np.mean(y)),threshold=threshold,baseline=metrics(baseline.predict_proba(Xte)[:,1]),catboost=metrics(p),hybrid=metrics(np.maximum(p,rules.astype(float))),features=FEATURES)
    MODEL.parent.mkdir(exist_ok=True); model.save_model(str(MODEL)); (MODEL.parent/'metrics.json').write_text(json.dumps(result,indent=2)); x.assign(fraud=y).to_csv(MODEL.parent/'synthetic.csv',index=False); print(json.dumps(result,indent=2))
if __name__=='__main__': train()
