"""Training decisions from resolved Meadow fights only. Preserve across relogs."""

def above_loss_limit(sample):
    # One loss in four (25%) still permits a harder area. A second loss
    # cannot be offset by the rest of the opening four. Don't demand two
    # more losses to discover that fact.
    return 4*sample.count('lost') > max(4,len(sample))


def meadow_benchmark_area(level, results):
    recent=[]
    for row in reversed(results):
        if row.get('area')=='kove' and row.get('levelAfter')==level and row.get('level')!=level:
            break
        if row.get('area')!='meadow' or row.get('result') not in ('lost','won'):
            continue
        if row.get('level')!=level:
            # Knocking out one member of a pack can grant a level, even on a loss.
            if row.get('result')=='lost' and row.get('levelAfter')==level:
                previous=[r['result'] for r in results if r.get('area')=='meadow' and
                          r.get('level')==row.get('level') and r.get('result') in ('won','lost')][-8:]
                if above_loss_limit(previous):
                    return 'kove'
            break
        recent.append(row['result'])
        if len(recent)>=8:
            break
    return 'kove' if above_loss_limit(recent) else 'meadow'


def victory_banner(frame):
    """Check the gold strokes and spaces of YOU WIN! in the native game HUD."""
    import numpy as np
    if frame.size != (960,608):
        return False
    r,g,b=np.asarray(frame.crop((394,160,622,188)).convert("RGB")).transpose(2,0,1)
    gold=(r>196)&(g>126)&(b<149)
    # Letter positions in the fixed 960x608 view. The gap between YOU
    # and WIN excludes ordinary yellow terrain and most attack effects.
    if not 1500 <= gold.sum() <= 3300 or gold[:,94:120].mean()>.12:
        return False
    strokes=(3,13,23,36,56,66,87,126,136,146,168,190,209,223)
    return sum(gold[:,x-1:x+2].sum()>=15 for x in strokes)>=13


def field_result(after, rows, xp):
    """Disambiguate a field-edge return from a defeat at the healer."""
    if after=='healer':
        return 'lost'
    if after in ('meadow','kove','forest','pass'):
        if any(r.get("event")=="victory banner" for r in rows):
            return 'won'
        entered=any(r.get('event')=='turn' and r.get('foes') for r in rows)
        finished=any(r.get('event') in ('confirmed equipped move','confirmed hit')
                     and r.get('before') and r.get('after')==[] for r in rows)
        returned=any(r.get('event')=='scene' and r.get('mode')=='field' for r in rows)
        return 'won' if entered and (finished and returned or (xp or 0)>0) else 'unresolved'
    if after!='town':
        return 'unresolved'
    if len(rows)>=2:
        hit,scene=rows[-2:]
        before=hit.get('before')
        if (hit.get('event')=='confirmed equipped move' and hit.get('actor')=='me'
                and isinstance(before,list) and len(before)==1 and isinstance(before[0],(int,float))
                and before[0]>0 and hit.get('after')==[]
                and scene.get('event')=='scene' and scene.get('mode')=='field'
                and isinstance(scene.get('seconds'),(int,float)) and isinstance(hit.get('seconds'),(int,float))
                and hit['seconds']<=scene['seconds']):
            # One fight supplies the rows. Require consecutive terminal events,
            # not an arbitrary rendering deadline. A later turn breaks the pair.
            # Partial XP alone is common after a loss against a group.
            return 'won' if (xp or 0)>0 else 'unresolved'
    return 'lost'
