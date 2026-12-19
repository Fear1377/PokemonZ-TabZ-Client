"""Short account of the last fights: python fightlog.py [minutes]"""
import json,sys,time
t=time.time()-60*float((sys.argv+[10])[1]);seen=[]
for l in open('level-fights.log',encoding='utf8',errors='replace'):
    try:r=json.loads(l)
    except ValueError:continue
    if r.get('atUnix',0)<t:continue
    g=r.get('log') or [];g=g if isinstance(g,list) else [g];new=g[len(seen):] if g[:len(seen)]==seen else g
    if g:seen=g
    e=r['event'];e={'one highlighted occupied floor click':'click'}.get(e,e)
    print(e,*[f'{k}={r[k]}' for k in ('n','health','hp','foes','move','tile','to','near','before','after') if k in r],*[x.replace('the character','ME').replace('Wild ','').replace(' used','') for x in new if 'Little' not in x],sep=' | ' if new else ' ')
