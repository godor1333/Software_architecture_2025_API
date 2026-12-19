import argparse,time,uuid,cv2,httpx
from .core import jpeg

def main():
    p=argparse.ArgumentParser(); p.add_argument('--source',default='artifacts/demo.mp4'); p.add_argument('--fps',type=float,default=2); p.add_argument('--url',default='http://127.0.0.1:8000'); p.add_argument('--camera',default='demo'); p.add_argument('--max-frames',type=int,default=80); a=p.parse_args(); cap=cv2.VideoCapture(int(a.source) if a.source.isdigit() else a.source); fps=cap.get(cv2.CAP_PROP_FPS) or 5; stride=max(1,round(fps/max(.1,a.fps))); n=sent=0
    if not cap.isOpened(): raise RuntimeError('Cannot open video')
    with httpx.Client(timeout=20) as c:
        before=c.get(a.url+'/analytics').json()['frames']
        while sent<a.max_frames:
            ok,im=cap.read()
            if not ok: break
            if n%stride==0:
                im=cv2.resize(im,(384,384)); fid=str(uuid.uuid4()); r=c.post(a.url+'/frames',params={'camera':a.camera,'frame_id':fid},content=jpeg(im),headers={'Content-Type':'image/jpeg'}); r.raise_for_status(); sent+=1; print('ACCEPTED',fid,flush=True)
            n+=1
        cap.release(); deadline=time.monotonic()+120
        while time.monotonic()<deadline:
            s=c.get(a.url+'/analytics').json()
            if s['frames']>=before+sent: print('ANALYTICS',s); return
            time.sleep(1)
        raise RuntimeError('Processing timeout: check docker compose logs detect incident')
if __name__=='__main__': main()
