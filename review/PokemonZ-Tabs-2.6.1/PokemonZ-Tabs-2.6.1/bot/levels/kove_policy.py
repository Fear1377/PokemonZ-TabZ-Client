"""Choose a useful approach tile for a solo Karp Kove turn."""
import numpy as np

WATER_TARGETS = {"magikarp", "feebas"}


def approach(foes, points, attack_range=2, prepare_next_turn=False, escape_tiles=None):
    """Choose a highlighted tile that closes on a positively identified fish.

    Prefer a tile that puts a fish in range. Prefer the cheaper step when several
    tiles do, so additional movement remains available for the rest of the turn.
    """
    targets = [(foe["du"], foe["dv"]) for foe in foes if visible_water_target(foe)]
    if not targets:
        return None
    current = min(abs(u) + abs(v) for u, v in targets)
    if prepare_next_turn and current <= attack_range:
        return None
    walkable = set(points)
    exits_available = walkable if escape_tiles is None else set(escape_tiles)
    options = []
    for u, v in walkable:
        distances = [abs(u - tu) + abs(v - tv) for tu, tv in targets]
        distance = min(distances)
        in_range = sum(0 < gap <= attack_range for gap in distances)
        exits = sum((u + du, v + dv) in exits_available or (u + du, v + dv) == (0, 0)
                    for du, dv in ((1, 0), (-1, 0), (0, 1), (0, -1)))
        if prepare_next_turn and (distance > attack_range or exits < 2):
            continue
        if 0 < distance < current:
            options.append((max(attack_range, distance), -in_range, not exits, abs(u) + abs(v), u, v))
    if not options:
        return None
    _, _, _, _, u, v = min(options)
    return u, v


def visible_water_target(foe):
    return foe.get("kind") in WATER_TARGETS and not foe.get("hidden")


def fish_in_range(foes, step, attack_range=2):
    u,v=step
    return any(0<abs(u-foe["du"])+abs(v-foe["dv"])<=attack_range
               for foe in foes if visible_water_target(foe))


def flank(foes, points, escape_tiles, attack_range=2):
    """Reach a different angle on a blocked fish via a highlighted tile with exits."""
    targets=[(foe["du"],foe["dv"]) for foe in foes if visible_water_target(foe)]
    exits=set(escape_tiles)|{(0,0)}
    options=[]
    for u,v in points:
        if sum((u+x,v+y) in exits for x,y in ((1,0),(-1,0),(0,1),(0,-1)))<2:
            continue
        distance=min((abs(u-tu)+abs(v-tv) for tu,tv in targets if u*tv!=v*tu),default=0)
        if 0<distance<=attack_range:
            options.append((distance,abs(u)+abs(v),u,v))
    if options:
        _,_,u,v=min(options)
        return u,v
    return None


def local_sand(frame, origin):
    """Sample plain sand near Budew when the far edge of the arena is covered."""
    x,y=origin
    pixels=np.asarray(frame)[max(35,y-54):min(375,y+54),max(30,x-116):min(818,x+116)].reshape(-1,3).astype(np.int16)
    red,green,blue=pixels.T
    sand=(red>=112)&(red>=green)&(red-green<=48)&(green-blue>=18)&(blue>=55)&(red<=250)
    if np.count_nonzero(sand)<220:
        return None
    colors,n=np.unique(pixels[sand],axis=0,return_counts=True)
    index=int(n.argmax())
    return colors[index].astype(float) if n[index]>=220 else None
