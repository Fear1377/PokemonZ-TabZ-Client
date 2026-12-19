"""Have the single saved character train by normal visible Meadow encounters."""
from play import *
import fast_io
import seek,recover
from datetime import datetime,UTC
def log(event,**q):
    r=dict(time=datetime.now(UTC).isoformat(),event=event,**q)
    with (b/'meadow-events.jsonl').open('a') as f:f.write(json.dumps(r)+'\n')
    print(json.dumps(r),flush=True)
def meadow_trial(target):
    for n in range(4):
        if (b/'stop-battle-loop').exists():return
        for _ in range(16):
            try:im=fast_io.snap();break
            except RuntimeError:time.sleep(.3)
        else:log('needs visible game');return
        lv=level_badge.read(im)['level']
        if lv and lv>=target:save(im,'goal-'+str(lv));log('goal',level=lv);return
        if not roster(im):
            if recover.applicable(im):
                log('automatic normal healer acknowledgement',level=lv);recover.heal_and_return();recover.save_hp(1);im=fast_io.snap()
            hp=recover.load_hp()
            if hp<.72 and (seek.same_field(im) or recover.in_town(im)):
                ok=recover.heal_trip();log('healed before next fight' if ok else 'heal trip failed',hpBefore=round(hp,2),level=lv);im=fast_io.snap()
            in_kove=(np.mean(np.abs(np.asarray(im.crop((855,65,958,81)),dtype=float)-np.asarray(Image.open(b/'kove-level8.png').convert('RGB').crop((855,65,958,81)),dtype=float)))<3)
            if not seek.same_field(im) and not in_kove:
                save(im,'meadow-route-check');log('route review',level=lv);return
            log('seeking Sentret or Zigzagoon',level=lv)
            sys.argv.append('--meadow-species')
            try:ok=seek.approach(90)
            finally:sys.argv.pop()
            if not ok:log('search needs review');return
        log('entering active fight',level=lv)
        with (b/'meadow-continuous.log').open('ab') as out:
            old=out.tell()
            r=subprocess.run([sys.executable,'-u',str(b.parent/'levels/battle_loop.py'),'--target',str(target),'--species','meadow_gold','meadow_brown','wild_rattata','bidoof','--growth-probe','--seconds','285'],stdout=out,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        with (b/'meadow-continuous.log').open('rb') as rr:rr.seek(old);result=rr.read().decode(errors='replace')
        if 'UNCONFIRMED:' in result:
            log('unconfirmed attack; review');return
        if r.returncode and 'Active window is not the 960x608' not in result:
            log('controller error',error=result[-400:]);return
        for _ in range(12):   # a reward popup can cover the game for a moment
            try:end=fast_io.snap()
            except RuntimeError:time.sleep(.4);continue
            if not roster(end) and seek.same_field(end):log('fight won',hp=round(recover.load_hp(),2),level=level_badge.read(end)['level'],progress=float(level_badge.portrait_progress(end) or 0))
            break
        if (b/'meadow-checkpoint').exists():
            log('requested encounter boundary');return
        time.sleep(.4)
if __name__=='__main__':meadow_trial(30)
