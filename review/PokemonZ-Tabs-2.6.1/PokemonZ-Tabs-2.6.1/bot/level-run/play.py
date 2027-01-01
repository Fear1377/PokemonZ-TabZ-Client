from io import BytesIO
from pathlib import Path
import sys, time, json, subprocess, os
import numpy as np
from PIL import Image, ImageDraw
TABS=os.environ.get('PZ_CLIENT')=='tabs'
if not TABS:from guest import command
b=Path(__file__).resolve().parent
sys.path.insert(0,str(b.parent/'levels'))
import karp_vision,level_badge

def shell(code,*args,data=None,timeout=15):
    r=command(['sh','-c',code,'pz',*map(str,args)],data=data,timeout=timeout)
    if r.returncode:raise RuntimeError(r.stderr.decode(errors='replace')[-400:] or f'guest refused ({r.returncode})')
    return r.stdout
def game(code,*args):
    base='''set -eu
    test "$DISPLAY" = :87 && test ! -e /dev/snd && test ! -e /mnt/wslg
    w=$(xdotool search --onlyvisible --name '^Pokemon Z$' | while read w; do
      if xwininfo -id "$w" | grep -q 'Width: 960'; then echo "$w"; break; fi
    done)
    test -n "$w" && test "$(xdotool getwindowname "$w")" = "Pokemon Z"
    '''
    return shell(base+code,*args)
def snap():
    raw=game('xwd -id "$w" -silent | magick xwd:- -depth 8 rgb:-')
    if len(raw)!=960*608*3:raise RuntimeError('Unexpected game geometry')
    return Image.frombytes('RGB',(960,608),raw)
def save(im,name):
    im=im.copy();ImageDraw.Draw(im).rectangle((0,450,357,607),fill=(30,30,30))
    p=b/(name+'.png');im.save(p)
    try:
        import capstore; capstore.note(p,im); capstore.sweep()      # one line of facts per picture; only the newest pictures stay
    except Exception: pass
    return p
def click(x,y):
    game('test "$(xdotool getactivewindow getwindowname)" = "Pokemon Z"; xdotool mousemove --window "$w" "$1" "$2" click 1',int(x),int(y))
def move(key,seconds):
    assert key in ('Left','Right','Up','Down')
    game('test "$(xdotool getactivewindow getwindowname)" = "Pokemon Z"; trap \'xdotool keyup "$1"\' EXIT; xdotool keydown "$1"; sleep "$2"; xdotool keyup "$1"',key,seconds)
def focus():
    game('xdotool windowactivate --sync "$w"')
def press_button(name):
    """Press a button of the game dialog that is open; False when there is no such button."""
    try:shell('wine /home/pzgame/world-ui.exe active button='+name+' >/dev/null');return True
    except RuntimeError:return False
def mp_label():
    out=shell('wine /home/pzgame/world-ui.exe "Pokemon Z" inspect | grep "^\\[616,548" | tail -1').decode(errors='replace').strip().split()
    try:return int(out[-1])
    except (ValueError,IndexError):return None
if TABS:
    import tabs_io
    from tabs_io import snap,click,move
    def shell(*_,**__):raise RuntimeError('No guest shell in PokemonZ Tabs')
    game=shell
    def focus():tabs_io.call('close_popups');tabs_io.call('focus')
    def press_button(name):return tabs_io.call('press_dialog',name)
    def mp_label():
        for x,y,t in tabs_io.call('labels'):
            if abs(x-616)<4 and abs(y-548)<4 and t.strip().isdigit():return int(t)
def part(im,x1,y1,x2,y2):
    """Pixels of one area. Turning the whole picture into an array for a few rows of it costs far more."""
    return np.asarray(im.crop((x1,y1,x2,y2))) if isinstance(im,Image.Image) else np.asarray(im)[y1:y2,x1:x2]
def roster(im):
    if im.info.get('hud',{}).get('log'):return True   # the battle log is only there in a fight; the bars can be almost empty
    z=part(im,868,65,890,295);a=((z==[173,239,74]).all(2)|(z==[240,96,48]).all(2)).sum(1)>3
    runs=np.where(a & ~np.r_[False,a[:-1]])[0]
    if len(runs)>=2:return True
    if len(runs)==1:
        # Almost-empty opponents have fewer than four lit pixels. The fixed
        # six-button battle pad distinguishes them from the exploration scene.
        pad=part(im,2,328,65,378).astype('int16')
        if not hasattr(roster,'pad'):
            with Image.open(b.parent/'silent-play/target-immediate-before.png') as ref:
                roster.pad=np.asarray(ref.convert('RGB'))[328:378,2:65].astype('int16')
        return bool(np.mean(np.abs(pad-roster.pad))<5)
    return False
TURN_COLORS=(0x23B14D,0xFFF752,0xFF7F26,0xFC3518,0x4E76AA,0xAE4EAF)


def owns_turn(im):
    from game_view import processing
    if processing(im):
        return False
    zone=part(im,376,468,585,574)
    red,green,blue=np.moveaxis(zone,-1,0)
    if np.count_nonzero((red>216)&(green>216)&(blue>216))<=450:
        return False
    packed=(red.astype(np.uint32)<<16)|(green.astype(np.uint32)<<8)|blue
    # The initial 10 has a gray background and a separate near-white numeral.
    if np.count_nonzero(packed==0xE3E3E3)>8000 and np.count_nonzero(packed==0xEEEEEE)>2500:
        return True
    return any(np.count_nonzero(packed==color)>4000 for color in TURN_COLORS)

def state(im, read_level=True, battle_turn=None):
    t=karp_vision.read(im)
    battle,own=(roster(im),owns_turn(im)) if battle_turn is None else battle_turn
    t.update(battle=battle,own=own,pp=level_badge.pp_value(im))
    if read_level:
        t["level"]=level_badge.read(im)
    # On its own turn the camera is centred on Budew, so a tree in front of it does not hide where it stands.
    if t['battle'] and t['own'] and len(t['budew'])!=1:
        near=[q for q in t['budew'] if abs(q['x']-476)<14 and abs(q['y']-241)<14]
        t['budew']=near[:1] or [dict(x=476,y=241,tint=0.0,hidden=True)]
    return t
if __name__=='__main__':
    mode=sys.argv[1]
    if mode=='click':click(*map(int,sys.argv[2:4]))
    elif mode=='move':move(sys.argv[2],float(sys.argv[3]))
    elif mode=='focus':focus()
    if mode in ('click','move','focus'):time.sleep(.4)
    im=snap();p=save(im,sys.argv[-1]);print(p.name,json.dumps(state(im)))
