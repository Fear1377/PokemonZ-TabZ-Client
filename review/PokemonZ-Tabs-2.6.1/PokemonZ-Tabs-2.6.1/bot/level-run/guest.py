"""Private mount, network, and Xvfb only; refuses the normal Windows/WSLg desktop."""
import json, os, subprocess, sys
from pathlib import Path
base=Path(__file__).resolve().parent
distro=json.loads((base/'guest.json').read_text(encoding='utf-8-sig'))['name']
assert distro.startswith('Codex-PokemonZ-Silent-')
def command(args,*,data=None,timeout=60):
    guest=['wsl.exe','-d',distro,'--cd','/','--exec','sh','-c',
           'set -eu; test -f /var/lib/pz/verified; ns=$(cat /var/lib/pz/namespace.pid); '
           'exec nsenter -t "$ns" -m -n -- runuser -u pzgame -- /usr/local/bin/pz-user "$@"','pz',*args]
    return subprocess.run(guest,input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,
                          creationflags=subprocess.CREATE_NO_WINDOW,env={**os.environ,'WSL_UTF8':'1'})
if __name__=='__main__':
    r=command(sys.argv[1:],timeout=None)
    sys.stdout.buffer.write(r.stdout)
    sys.stderr.buffer.write(r.stderr)
    sys.exit(r.returncode)
