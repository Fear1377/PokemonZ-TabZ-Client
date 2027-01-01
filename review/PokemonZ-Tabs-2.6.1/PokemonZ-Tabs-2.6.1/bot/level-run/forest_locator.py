"""Match tree canopies to the forest layer of the supplied world map."""
from functools import lru_cache
import json
from pathlib import Path
import numpy as np
import world
import world_routing

SOURCE = Path(__file__).with_name('world-forest.json')

# At night the forest entrance contains two different lawns and two tree
# species. Only the conifers occur in this layer of the supplied world map.
NIGHT_CROWNS = np.zeros((256,256),dtype=bool)
for green,blue in ((72,24),(56,20),(48,20),(52,32),(40,36)):
    NIGHT_CROWNS[green,blue]=True


def extract_trees(dmm):
    header, level = dmm.split('(1,1,1) = {', 1)
    codes = {line[1:3] for line in header.splitlines() if '/turf/WorldTrees/Forest' in line}
    rows = level.splitlines()[1:501]
    return [(x, y) for x in range(-40, 63) for y in range(42, 187)
            if rows[500-y-world.OFF[1]][2*(x+world.OFF[0]-1):2*(x+world.OFF[0])] in codes]


@lru_cache(maxsize=1)
def canopy_map():
    # The forest and a margin of at least 18 tiles on every side. One
    # sample represents four screen pixels. A tile projects to (8, +/-4).
    if not SOURCE.is_file():
        return None
    trees = json.loads(SOURCE.read_text())
    mask = np.zeros((992, 1984), np.float32)
    dy, dx = np.mgrid[-7:7, -6:6]
    crown = ((dy+.5)/7)**2 + ((dx+.5)/6)**2 < 1
    for r, u in trees:
        x, y = 8*(r+u-2), 4*(r-u+227)-11
        if 6 <= x <= mask.shape[1]-6 and 7 <= y <= mask.shape[0]-7:
            patch = mask[y-7:y+7, x-6:x+6]
            np.maximum(patch, crown, out=patch)
    tiles = np.array([(r,u) for r in range(-22,45) for u in range(60,169)
                      if world.area((r,u)) == 'Forest'], dtype=int)
    if not len(tiles):
        return None
    r,u = tiles.T
    # View starts at (48,24), with the character centered at (480,256).
    xs, ys = 8*(r+u-2)-108, 4*(r-u+227)-58
    from scipy.ndimage import uniform_filter
    totals = uniform_filter(mask, size=(88,196))[ys+44,xs+98] * (88*196)
    norm = np.sqrt(np.maximum(1, totals - totals**2/(88*196)))
    return mask, tiles, xs, ys, norm


@lru_cache(maxsize=1)
def canopy_spectrum():
    """One transform for the static canopy, shared by subsequent live views."""
    from scipy.fft import next_fast_len,rfftn
    mask=canopy_map()[0]
    shape=tuple(next_fast_len(n,real=True) for n in mask.shape)
    return shape,rfftn(mask,shape)


def canopy_scores(signal):
    from scipy.fft import rfftn,irfftn
    mask,tiles,xs,ys,norm=canopy_map()
    shape,spectrum=canopy_spectrum()
    # Only sample valid windows. At these offsets the signal stays inside the
    # map, so no padding for circular wraparound is necessary.
    image=rfftn(signal,shape)
    np.conjugate(image,out=image)
    image*=spectrum
    response=irfftn(image,shape,overwrite_x=True)
    return response[ys,xs]/(norm*np.sqrt((signal**2).sum()))


def canopy_signal(frame):
    if frame.size != (960,608) or frame.info.get('hud',{}).get('map') != 'Bug Bite Forest':
        return None
    data = canopy_map()
    if data is None:
        return None
    # Estimate the local grass colour in the current light. Ignore the HUD,
    # moving player and tiny details rather than matching sprite colours.
    view = np.asarray(frame if frame.mode=="RGB" else frame.convert('RGB'))[24:376,48:832]
    samples=view[::5,::5].astype(np.uint32)
    packed=(samples[:,:,0]<<16)|(samples[:,:,1]<<8)|samples[:,:,2]
    colors,count=np.unique(packed,return_counts=True)
    color=int(colors[count.argmax()])
    grass=(color>>16,(color>>8)&255,color&255)
    if grass[1] <= grass[0] or grass[1] < 36 or count.max() < packed.size*.12:
        return None
    delta=max(8,grass[1]*.14)
    if (grass==(44,72,0) and np.count_nonzero(packed==0x285c0c)>packed.size*.025
            and np.count_nonzero(packed==0x344818)>packed.size*.005):
        cover=NIGHT_CROWNS[view[:,:,1],view[:,:,2]]
    else:
        cover=np.zeros(view.shape[:2],dtype=bool)
        for ch in range(3):
            cover|=np.abs(view[:,:,ch].astype(np.int16)-grass[ch])>=delta
    signal = cover.reshape(88,4,196,4).mean((1,3),dtype=np.float32)
    signal -= signal.mean()
    if signal.std() < .22:
        return None
    return signal


def confirm_step(frame,origin,predicted):
    """Verify a proposed step against local trees, never choose a global position."""
    signal=canopy_signal(frame)
    if signal is None:
        return None
    mask,tiles,xs,ys,norm=canopy_map()
    # Include stationary, partial movement, overshoot and cross-axis drift.
    # This comparison cannot independently relocate a lost actor.
    lo=np.minimum(origin,predicted)-2
    hi=np.maximum(origin,predicted)+2
    ids=np.flatnonzero(((tiles>=lo)&(tiles<=hi)).all(1))
    if len(ids)<2 or world_routing.state(predicted) not in (1,4):
        return None
    scale=np.sqrt(np.square(signal).sum())
    values=[]
    for i in ids:
        x,y=xs[i],ys[i]
        correlation=np.einsum("ij,ij->",mask[y:y+88,x:x+196],signal)
        values.append(float(correlation/(norm[i]*scale)))
    best,runner_up=np.argsort(values)[-2:][::-1]
    if (tuple(tiles[ids[best]])!=predicted or values[best]<.66
            or values[best]-values[runner_up]<.11):
        return None
    return values[best],predicted


PASS_SOURCE=SOURCE.with_name('world-pass-trees.json')


def extract_pass_trees(dmm):
    header,level=dmm.split('(1,1,1) = {',1)
    codes={line[1:3] for line in header.splitlines() if '/turf/WorldTrees/Circle' in line}
    rows=level.splitlines()[1:501]
    return [(x,y) for x in range(-65,80) for y in range(145,269)
            if rows[500-y-world.OFF[1]][2*(x+world.OFF[0]-1):2*(x+world.OFF[0])] in codes]


@lru_cache(maxsize=1)
def pass_map():
    """Round crowns in the supplied layer-1 map, rendered at quarter size."""
    path=PASS_SOURCE
    if not path.exists():
        return None
    mask=np.zeros((1216,2400),np.float32)
    dy,dx=np.mgrid[-8:9,-8:8]
    tree=(((dx+.5)/7.5)**2+((dy+.5)/6.5)**2<1)|((abs(dx+.5)<2)&(dy>=0))
    for r,u in json.loads(path.read_text()):
        x,y=8*(r+u-64),4*(r-u+352)-10
        patch=mask[y-8:y+9,x-8:x+8]
        np.maximum(patch,tree,out=patch)
    tiles=np.array([(r,u) for r in range(-53,60) for u in range(165,248)
                    if world.area((r,u)) in ('Plains2','Beach')],dtype=int)
    if not len(tiles):
        return None
    r,u=tiles.T
    xs,ys=8*(r+u-64)-108,4*(r-u+352)-58
    from scipy.ndimage import uniform_filter
    totals=uniform_filter(mask,size=(88,196))[ys+44,xs+98]*(88*196)
    norm=np.sqrt(np.maximum(1,totals-totals**2/(88*196)))
    return mask,tiles,xs,ys,norm


def pass_ranking(frame):
    if frame.size!=(960,608) or frame.info.get("hud",{}).get("map")!="Blue Nest Pass":
        return []
    data=pass_map()
    if data is None:
        return []
    mask,tiles,xs,ys,norm=data
    rgb=np.array(frame.convert("RGB").crop((48,24,832,376)),dtype=np.int16)
    r,g,b=rgb.transpose(2,0,1)
    # Yellow crowns and brown trunks stand out against the flat green lawn.
    cover=(r*4>g*3)&(g>b+10)&(r>48)
    signal=cover.reshape(88,4,196,4).mean((1,3),dtype=np.float32)
    signal-=signal.mean()
    if signal.std()<.23:
        return []
    from scipy.signal import fftconvolve
    score=fftconvolve(mask,signal[::-1,::-1],mode='valid')[ys,xs]/(norm*np.sqrt((signal**2).sum()))
    return [(float(score[i]),tuple(map(int,tiles[i]))) for i in np.argsort(score)[-4:][::-1]]


def locate_pass(frame):
    ranked=pass_ranking(frame)
    if len(ranked)<2:
        return None
    (score,tile),(second,_)=ranked[:2]
    if score>=.69 and score-second>=.095 and world_routing.state(tile)==1:
        return score,tile
    return None


def locate(frame):
    signal=canopy_signal(frame)
    if signal is None:
        return None
    tiles=canopy_map()[1]
    score=canopy_scores(signal)
    best, other = np.argsort(score)[-2:][::-1]
    tile = tuple(map(int,tiles[best]))
    # A blocked winner or ambiguous arrangement cannot justify a step.
    if score[best] < .66 or score[best]-score[other] < .11 or world_routing.state(tile) != 1:
        return None
    return float(score[best]), tile


if __name__ == '__main__':
    dmm = (SOURCE.parents[4]/'World (1).dmm').read_text(encoding='utf8', errors='replace')
    SOURCE.write_text(json.dumps(extract_trees(dmm), separators=(',',':'))+'\n',encoding='ascii',newline='\n')
    PASS_SOURCE.write_text(json.dumps(extract_pass_trees(dmm), separators=(',',':'))+'\n',encoding='ascii',newline='\n')
