"""Open PokemonZ Tabs on its hidden desktop, join Pokemon Z with the the character tab and pick the saved character."""
from play import *
import tabs_io as t
EXE=b.parents[1]/'outputs/PokemonZ-Tabs/PokemonZTabs.exe'
DATA=Path(os.environ['LOCALAPPDATA'])/'PokemonZTabs'
def near(im,ref,box,limit):
    return np.mean(abs(np.array(im.crop(box),dtype=float)-np.array(ref.crop(box),dtype=float)))<limit
def title(im):return near(im,Image.open(b/'t2.png').convert('RGB'),(270,195,700,365),9)
def slots(im):return near(im,Image.open(b/'slots.png').convert('RGB').crop((120,109,1080,717)),(406,69,510,189),10)
def ensure():
    if os.environ.get('PZ_TABS_INFO'):   # started by the app, in a tab that is already playing
        try:t.call('game')
        except Exception:raise SystemExit('The game in this tab was closed')
        if snap().info.get("hud",{}).get("map"):
            return
    elif not t.alive():t.launch(EXE,DATA);time.sleep(4)
    else:
        try:t.call('form')
        except RuntimeError as e:
            if "isn't open" in str(e):t.call('restart');time.sleep(5)
    s=t.call('state')
    if not s['game']:
        print('joining the game in PokemonZ Tabs',flush=True);t.call('press_app','Log in')
        end=time.monotonic()+120
        while time.monotonic()<end and not t.call('state')['game']:time.sleep(1)
    end=time.monotonic()+60
    while time.monotonic()<end:
        t.call('close_popups');im=snap()
        if slots(im):break
        if title(im):focus();click(483,423);time.sleep(1.2);continue
        if level_badge.read(im)['level'] or roster(im):return
        time.sleep(.6)
    else:
        snap().save(b/'tabs-join.png');raise RuntimeError('The game opened but the character screen was not recognised')
    click(464,126);time.sleep(2.5);focus();time.sleep(.6)
    print('character picked:',level_badge.read(snap()),flush=True)
if __name__=='__main__':ensure()
