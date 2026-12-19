"""python keep.py <minutes> <script> <args>...: runs a walking script and starts it again when it stops with an error, so Roselia never stands unattended."""
import subprocess,sys,time; from pathlib import Path
B=Path(__file__).resolve().parent; end=time.time()+60*float(sys.argv[1]); n=0
while time.time()<end and not (B/'mouse-trouble').exists() and not (B/'stop-keep').exists():
    t=time.time(); (B/'quest-mode').touch(); r=subprocess.run([sys.executable,'-u',*sys.argv[2:]]).returncode
    if r==0: break
    n=n+1 if time.time()-t<60 else 1; print(time.strftime('%H:%M:%S'),'stopped with an error, starting again',n,flush=True)
    if n>6: print('too many errors in a row',flush=True); break
    time.sleep(3*n)
print(time.strftime('%H:%M:%S'),'keep: finished',flush=True)
