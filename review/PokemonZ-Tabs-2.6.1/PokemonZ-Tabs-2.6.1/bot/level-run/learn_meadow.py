import sys; sys.argv=['x']; sys.path[:0]=['.','../levels']
import numpy as np,fast_io,any_vision as V,json
from PIL import Image
from collections import Counter
U=open('meadow-pics.txt').read().split('\n'); acc={}; sizes=Counter()
for f in U[::3]:
    a=np.asarray(fast_io._day(Image.open(f).convert('RGB'))); ox,oy,sc,N=V.arena(a)
    if sc<.8: continue
    sizes[N]+=1; X=np.arange(-N*32,N*32)+ox; Y=np.arange(-40,N*32)+oy; ok=((Y>=20)&(Y<322))[:,None]&((X>=0)&(X<829))[None]
    p=a[np.clip(Y,0,607)][:,np.clip(X,0,959)].astype(np.uint32); k=(p[...,0]<<16|p[...,1]<<8|p[...,2])+1; acc.setdefault(N,[]).append(np.where(ok,k,0))
print('arena sizes',sizes); C=Counter()
for N,L in acc.items():
    if len(L)<12: continue
    S=np.stack(L[:140]); S.sort(0); n=S.shape[0]; best=np.zeros(S.shape[1:],int); val=np.zeros(S.shape[1:],np.uint32); run=np.zeros(S.shape[1:],int)
    for i in range(n):
        run=np.where((i>0)&(S[i]==S[i-1]),run+1,1) if i else np.ones(S.shape[1:],int); b=(run>best)&(S[i]>0); best=np.where(b,run,best); val=np.where(b,S[i],val)
    seen=(S>0).sum(0); good=(best>=.3*seen)&(seen>=10)
    yy,xx=np.mgrid[-40:N*32,-N*32:N*32]; u=xx/64+yy/32; v=-xx/64+yy/32; good&=(u>-.3)&(v>-.3)&(u<N)&(v<N)
    for c,m in zip(*np.unique(val[good]-1,return_counts=True)): C[(int(c)>>16,int(c)>>8&255,int(c)&255)]+=int(m)
f=np.array((80,184,24.)); T=[f,*V.tints(f).values()]
pal=[c for c,m in C.most_common(200) if m>=6 and max(c)>0 and min(np.abs(np.array(c)-t).max() for t in T)>4]
print(len(pal),pal[:60]); json.dump(pal,open('meadow-palette.json','w'))
