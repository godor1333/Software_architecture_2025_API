import json,time,torch,numpy as np
from torch.nn import functional as F
from .vision import GridNet,prep,decode,G,N,LABELS,Box
from .synthetic import scene,video
from pathlib import Path
def target(boxes):
    t=torch.zeros(3,5,G,G)
    for b in boxes:
        x,y,X,Y=b.xyxy; cx=(x+X)/2/N*G; cy=(y+Y)/2/N*G; i=int(cx); j=int(cy); c=LABELS.index(b.label); t[c,:,j,i]=torch.tensor([1,cx-i,cy-j,(X-x)/N,(Y-y)/N])
    return t
def iou(a,b):
    x,y,X,Y=a; u,v,U,V=b; inter=max(0,min(X,U)-max(x,u))*max(0,min(Y,V)-max(y,v)); return inter/((X-x)*(Y-y)+(U-u)*(V-v)-inter+1e-8)
def baseline(im):
    masks=[(im[:,:,0]>110)&(im[:,:,0]<180),(im[:,:,1]>190)&(im[:,:,2]>210),(im[:,:,1]>70)&(im[:,:,1]<140)&(im[:,:,2]>210)]; out=[]
    for label,mask in zip(LABELS,masks):
        y,x=np.where(mask)
        if len(x)>10: out.append(Box(label,(x.min(),y.min(),x.max()+1,y.max()+1)))
    return out
def evaluate(pairs):
    counts={c:[0,0,0] for c in LABELS}
    for truth,pred in pairs:
        for c in LABELS:
            ts=[b for b in truth if b.label==c]; ps=sorted([b for b in pred if b.label==c],key=lambda b:-b.score); used=set()
            for p in ps:
                match=next((i for i,t in enumerate(ts) if i not in used and iou(t.xyxy,p.xyxy)>=.5),None)
                if match is None: counts[c][1]+=1
                else: used.add(match); counts[c][0]+=1
            counts[c][2]+=len(ts)-len(used)
    return {c:dict(tp=t,fp=f,fn=n,precision=round(t/max(1,t+f),4),recall=round(t/max(1,t+n),4),f1=round(2*t/max(1,2*t+f+n),4)) for c,(t,f,n) in counts.items()}
def main():
    torch.manual_seed(7); torch.set_num_threads(2); rng=np.random.default_rng(7); Path('artifacts').mkdir(exist_ok=True)
    tr=[scene(rng) for _ in range(600)]; te=[scene(np.random.default_rng(10000+i)) for i in range(200)]
    X=torch.stack([prep(f) for f,b in tr]); Y=torch.stack([target(b) for f,b in tr]); net=GridNet(); opt=torch.optim.AdamW(net.parameters(),lr=.003); losses=[]
    for ep in range(25):
        net.train(); ls=[]
        for ix in torch.randperm(len(X)).split(32):
            p=net(X[ix]); t=Y[ix]; mask=t[:,:,0].bool(); obj=F.binary_cross_entropy_with_logits(p[:,:,0],t[:,:,0],pos_weight=torch.tensor(35.)); reg=F.smooth_l1_loss(p[:,:,1:].permute(0,1,3,4,2)[mask].sigmoid(),t[:,:,1:].permute(0,1,3,4,2)[mask]); loss=obj+8*reg; opt.zero_grad(); loss.backward(); opt.step(); ls.append(loss.item())
        losses.append(round(float(np.mean(ls)),5)); print(ep+1,losses[-1],flush=True)
    net.eval(); torch.save(net.state_dict(),'artifacts/grid_yolo.pt'); start=time.perf_counter()
    with torch.inference_mode(): pred=[decode(net(prep(f)[None])[0],f.shape) for f,b in te]
    result={'train_frames':600,'test_frames':200,'threshold':.65,'iou':.5,'loss':losses,'model':evaluate([(b,p) for (_,b),p in zip(te,pred)]),'baseline':evaluate([(b,baseline(f)) for f,b in te]),'inference_ms':round((time.perf_counter()-start)*1000/len(te),2)}
    Path('artifacts/metrics.json').write_text(json.dumps(result,indent=2)); video('artifacts/demo.mp4'); print(json.dumps(result,indent=2))
if __name__=='__main__': main()
