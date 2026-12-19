"""Open one of the game's own windows by its toolbar button, keep it off the screen, save a picture of it."""
import os,sys,time,ctypes as C; sys.path[:0]=['.','../pz-tabs']
import tabs_io as t,hd
u=hd.mine; H=hd.p.HANDLE; G=t.call('game')
u.GetForegroundWindow.restype=H
if os.environ.get('PZ_HIDDEN'): DESK=hd.Desk('PZTabsPlay')      # the game's windows are on that desktop, out of reach from here otherwise
def wins(): return {int(d[0],16):d for d in t.call('dump') if d[1]=='#32770' and d[4] and int(d[0],16)!=G and 'dreamseeker' in d[5]}
def off(h): u.SetWindowPos(H(h),None,-15000,200,0,0,0x1|0x4|0x10)
def shot(h,name): t.call('shot',str(hd.Path(name).resolve()),h)
def wclick(h,x,y):
    """Click in one of those windows (client coordinates) without the mouse."""
    from ctypes import wintypes as W
    q=W.POINT(x,y); u.ClientToScreen(H(h),C.byref(q)); sx,sy=q.x,q.y; node=h
    u.GetWindow.restype=H
    while True:
        c=u.GetWindow(H(node),5); hit=None
        while c:
            r=W.RECT(); u.GetWindowRect(H(c),C.byref(r))
            if u.IsWindowVisible(H(c)) and r.left<=sx<r.right and r.top<=sy<r.bottom: hit=c; break
            c=u.GetWindow(H(c),2)
        if not hit: break
        node=hit
    q=W.POINT(sx,sy); u.ScreenToClient(H(node),C.byref(q)); l=(q.y&0xffff)<<16|(q.x&0xffff)
    hd.p.post(node,0x200,0,l); time.sleep(.03); hd.p.post(node,0x201,1,l); time.sleep(.03); hd.p.post(node,0x202,0,l)
if __name__=='__main__':
    before=set(wins()); fg=u.GetForegroundWindow()
    t.click(int(sys.argv[1]),int(sys.argv[2])); new=[]
    for _ in range(12):
        time.sleep(.1); new=[h for h in wins() if h not in before]
        for h in new: off(h)
        if new: break
    time.sleep(1); print('focus kept',fg==u.GetForegroundWindow())
    for i,h in enumerate(new): print(hex(h),wins().get(h,[0]*4)[2:4]); shot(h,f'win{i}.png')
