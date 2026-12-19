import cv2,numpy as np
from .vision import N,Box
def scene(rng,helmet=None,vest=None,cx=None):
    im=np.full((N,N,3),int(rng.integers(30,65)),np.uint8); im=np.clip(im.astype(np.int16)+rng.normal(0,5,im.shape),0,255).astype(np.uint8)
    if helmet is None: helmet=bool(rng.integers(2))
    if vest is None: vest=bool(rng.integers(2))
    if cx is None: cx=int(rng.integers(15,82))
    top=int(rng.integers(7,22)); width=int(rng.integers(15,23)); height=int(rng.integers(45,65)); bottom=min(94,top+height); x=cx-width//2; x2=x+width
    cv2.rectangle(im,(x,top),(x2-1,bottom-1),(153,140,126),-1); boxes=[Box('person',(x,top,x2,bottom))]
    if helmet:
        a=(cx-7,top+1,cx+7,top+9); cv2.rectangle(im,(a[0],a[1]),(a[2]-1,a[3]-1),(5,225,250),-1); boxes.append(Box('helmet',a))
    if vest:
        a=(x+2,top+15,x2-2,top+31); cv2.rectangle(im,(a[0],a[1]),(a[2]-1,a[3]-1),(8,105,250),-1); boxes.append(Box('vest',a))
    return im,boxes
def video(path):
    rng=np.random.default_rng(99); writer=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*'mp4v'),5,(384,384))
    if not writer.isOpened(): raise RuntimeError('video encoder unavailable')
    for helmet,vest,cx in [(True,True,28),(False,True,30),(True,False,32),(True,True,76)]:
        for _ in range(10):
            frame,_=scene(rng,helmet,vest,cx); writer.write(cv2.resize(frame,(384,384),interpolation=cv2.INTER_NEAREST))
    writer.release()
