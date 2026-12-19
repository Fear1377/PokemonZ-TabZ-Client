"""One isolated, observed use of Growth on the character when an opening attack is unavailable."""
from play import *
from precise_hit import grid_origin
from confirm_cast import feed
from move_footprint import GRASS_AIM,SAND_AIM
from karp_vision import mask_for
import fast_io

def eligible(st,im):
    if not st['battle'] or not st['own'] or st['pp']!=6 or len(st['budew'])!=1:return False
    if level_badge.mp_value(im)!=3:return False
    if len(st['wild'])<1:return False
    p=st['budew'][0]
    # Do not sacrifice a credible immediate attacking opportunity even against an ambiguous rat.
    # Unidentified purple sprites may be the friendly Little Rattie. The
    # roster gate already adds proven enemy rats to wild when safe to target.
    return all(abs(p['x']-f['x'])/32+abs(p['y']-f['y'])/16>6 for f in st['wild'])

def attempt(im,st,record):
    if not eligible(st,im):return 'wait'
    player=st['budew'][0];origin=grid_origin(player)
    stamp=str(time.time_ns())
    before=save(im,stamp+'-growth-before');old=feed(before)
    fast_io.click(743,546);time.sleep(.64)
    after=fast_io.snap();fp=save(after,stamp+'-growth-selected');lines=feed(fp)
    def proof(lines):
        joined=' '.join(lines).lower()
        return 'growth' in joined and any(w in joined for w in ('rose','stage','rais','increas','boost','went up'))
    if proof(lines) and old!=lines:
        record('Growth buff confirmed on selection',stamp=stamp,feed=lines);return 'buff'
    x,y=origin
    patch=np.asarray(after)[y-10:y+11,x-17:x+18]
    yy,xx=np.ogrid[-10:11,-17:18];inside=np.abs(xx)/32+np.abs(yy)/16<.62
    if mask_for(patch,GRASS_AIM+SAND_AIM)[inside].mean()<.33 or not eligible(state(after),after):
        record('Growth selected; no confirmed self-target',stamp=stamp,pp=level_badge.pp_value(after));return 'selected'
    fast_io.hover(x,y);time.sleep(.18)
    still=fast_io.snap();new=state(still)
    if not eligible(new,still) or grid_origin(new['budew'][0])!=origin:return 'selected'
    fast_io.click_here(x,y);time.sleep(.85)
    finish=fast_io.snap();log=feed(save(finish,stamp+'-growth-result'))
    ok=proof(log) and log!=old
    record('Growth self-buff confirmed' if ok else 'Growth unconfirmed once',stamp=stamp,log=log,pp=level_badge.pp_value(finish))
    return 'buff' if ok else 'selected'
