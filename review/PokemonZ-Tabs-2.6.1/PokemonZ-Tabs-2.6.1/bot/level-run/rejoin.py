"""Reconnect the single verified Meadow account only after a coordinated sole-game test."""
from play import *
from PIL import ImageStat,ImageChops
import os
def relaunch():
    ok=shell("ps -eo user,comm | grep -E '^pzgame +byond.exe$'").strip()
    if not ok:raise RuntimeError('No authenticated Meadow pager is available')
    if shell("ps -eo user,comm | grep -E '^pzgame +dreamseeker.exe$' || true").strip():raise RuntimeError('Meadow game already exists')
    print(shell('python3 /home/pzgame/null-proof.py').decode().splitlines()[-1],flush=True)
    code='''cd /opt/pz/byond/bin && export WINEDLLOVERRIDES="winewayland.drv=d;winepulse.drv=b;winealsa.drv=d;wineoss.drv=d;winecoreaudio.drv=d;winemenubuilder.exe=d;mscoree=d"; exec wine dreamseeker.exe "byond://207.180.218.157:55290" >/home/pzgame/levelrejoin.log 2>&1'''
    log=(b/'rejoin-host.log').open('ab')
    proc=subprocess.Popen([sys.executable,str(b/'guest.py'),'sh','-c',code],stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
    (b/'last-game-wrapper.pid').write_text(str(proc.pid))
    ref=Image.open(b/'t2.png').convert('RGB')
    end=time.monotonic()+120
    while time.monotonic()<end:
        try:
            im=snap()
            if np.mean(abs(np.array(im.crop((270,195,700,365)),dtype=float)-np.array(ref.crop((270,195,700,365)),dtype=float)))<5:break
        except RuntimeError:pass
        time.sleep(.6)
    else:raise RuntimeError('Game title did not render')
    focus();click(483,423)
    slot=Image.open(b/'slots.png').convert('RGB').crop((120,109,1080,717))
    end=time.monotonic()+12
    while time.monotonic()<end:
        im=snap()
        r=(406,69,510,189)
        if np.mean(abs(np.array(im.crop(r),dtype=float)-np.array(slot.crop(r),dtype=float)))<7:break
        time.sleep(.25)
    else:raise RuntimeError('Existing character selector did not match the saved slot.')
    click(464,126);time.sleep(1.5)
    shell('''w=$(xdotool getactivewindow); if test -z "$(xdotool getwindowname "$w")" && xwininfo -id "$w" | grep -q 'Width: 400' && xwininfo -id "$w" | grep -q 'Height: 400'; then xdotool windowclose "$w"; fi''')
    time.sleep(.6);focus();im=snap();save(im,'saved-resumed-'+str(int(time.time())))
    print('Resumed existing slot:',level_badge.read(im),flush=True)
if __name__=='__main__':relaunch()
