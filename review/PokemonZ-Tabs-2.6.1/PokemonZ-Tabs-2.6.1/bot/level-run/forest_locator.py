"""Match tree canopies to the forest layer of the supplied world map."""
from functools import lru_cache
import json
from pathlib import Path
import numpy as np
import world
import world_routing

SOURCE = Path(__file__).with_name('world-forest.json')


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


def locate(frame):
    if frame.size != (960,608) or frame.info.get('hud',{}).get('map') != 'Bug Bite Forest':
        return None
    data = canopy_map()
    if data is None:
        return None
    # Estimate the local grass colour in the current light. Ignore the HUD,
    # moving player and tiny details rather than matching sprite colours.
    view = np.asarray(frame.convert('RGB'))[24:376,48:832]
    samples = view[::5,::5].reshape(-1,3)
    colors, count = np.unique(samples,axis=0,return_counts=True)
    grass = colors[count.argmax()].astype(np.int16)
    if grass[1] <= grass[0] or grass[1] < 36 or count.max() < len(samples)*.12:
        return None
    cover = np.max(np.abs(view-grass),axis=2) >= max(8, grass[1]*.14)
    signal = cover.reshape(88,4,196,4).mean((1,3),dtype=np.float32)
    signal -= signal.mean()
    if signal.std() < .22:
        return None
    from scipy.signal import fftconvolve
    mask, tiles, xs, ys, norm = data
    score = fftconvolve(mask,signal[::-1,::-1],mode='valid')[ys,xs] / (norm*np.sqrt((signal**2).sum()))
    best, other = np.argsort(score)[-2:][::-1]
    tile = tuple(map(int,tiles[best]))
    # A blocked winner or ambiguous arrangement cannot justify a step.
    if score[best] < .66 or score[best]-score[other] < .11 or world_routing.state(tile) != 1:
        return None
    return float(score[best]), tile


if __name__ == '__main__':
    dmm = (SOURCE.parents[4]/'World (1).dmm').read_text(encoding='utf8', errors='replace')
    SOURCE.write_text(json.dumps(extract_trees(dmm), separators=(',',':'))+'\n',encoding='ascii',newline='\n')
