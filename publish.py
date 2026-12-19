"""Maintainer command for a private TabZ release. No upload without --publish."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from http.client import HTTPSConnection
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
OWNER = 'Fear1377'
NAME = 'PokemonZ-TabZ-Client'
REPO = f'{OWNER}/{NAME}'
URL = f'https://github.com/{REPO}.git'
API = '/repos/' + REPO


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()


def prepare(include_video):
    require(git('branch','--show-current') == 'main' and not git('status','--porcelain'),
            'Use a clean main branch and review all changes before publishing.')
    if 'origin' in git('remote').splitlines():
        for args in [(), ('--push',)]:
            require(git('remote','get-url',*args,'--all','origin') == URL, 'Unexpected Git remote.')
    version = (ROOT/'VERSION').read_text().strip()
    require(re.fullmatch(r'\d+\.\d+\.\d+(?:-[a-z0-9.]+)?',version), 'Invalid version.')
    tag = 'v'+version
    commit = git('rev-parse','--verify',tag+'^{commit}')
    subprocess.run(['git','merge-base','--is-ancestor',commit,'main'],cwd=ROOT,check=True)
    package = ROOT/'dist'/f'TabZ-{tag}-win64.zip'
    sums = package.with_suffix('.zip.sha256')
    require(sums.read_text().split() == [checksum(package),package.name], 'Checksum mismatch.')
    with ZipFile(package) as z:
        require(z.read('REVISION.txt').decode().strip() == commit, 'Package and tag differ.')
        require(z.read('VERSION').decode().strip() == version and not z.testzip(), 'Invalid ZIP.')
    files = [package,sums]
    if include_video:
        require(tag == 'v0.1.0-beta.1','The recorded demo is for the first beta only.')
        files.append(ROOT/'recordings/Mellow-Meadow-live.mp4')
    for f in files:
        print(f.name, f.stat().st_size, 'bytes')
    print('Private repository:', REPO, '| branch main |', tag, commit)
    return tag,commit,files


def checksum(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def github_client():
    # Ask the configured Git helper only for the intended GitHub account.
    # Keep the authorization in memory, never in Git config, command arguments or output.
    query = f'protocol=https\nhost=github.com\nusername={OWNER}\n\n'
    reply = subprocess.run(['git','credential','fill'],input=query,cwd=ROOT,text=True,
                           stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False,env=dict(os.environ,GIT_TERMINAL_PROMPT='0',
                           GCM_INTERACTIVE='never'))
    require(reply.returncode == 0, 'GitHub sign-in required. Run publish-version.cmd and follow the Git Credential Manager prompt.')
    auth = dict(line.split('=',1) for line in reply.stdout.splitlines() if '=' in line)
    require(auth.get('password'),'Sign in with Git Credential Manager first.')

    def request(path, method='GET', data=None, asset=None, optional=False):
        headers = {'User-Agent':'TabZ-release','Authorization':'Bearer '+auth['password'],
                   'Accept':'application/vnd.github+json'}
        host = 'api.github.com'
        body = None
        if asset:
            host = 'uploads.github.com'
            headers['Content-Type'] = {'.mp4':'video/mp4','.zip':'application/zip'}.get(asset.suffix,'text/plain')
            body = asset.read_bytes()
        elif data is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(data).encode()
        conn = HTTPSConnection(host,timeout=180)
        try:
            conn.request(method,path,body=body,headers=headers)
            response = conn.getresponse()
            raw = response.read()
            if response.status==404 and optional:
                return None
            require(response.status in (200,201), f'GitHub returned {response.status} on {method} {path}.')
            return json.loads(raw)
        finally:
            conn.close()
    return request


def publish(tag,commit,files):
    api = github_client()
    user = api('/user')
    require(user.get('login')==OWNER and user.get('id')==370978268,'Unexpected GitHub account.')
    repo = api(API,optional=True)
    if repo is None:
        repo = api('/user/repos','POST',{'name':NAME,'private':True,'auto_init':False,
                    'description':'TabZ Windows client, navigation, combat controls and verified beta releases'})
    require(repo.get('full_name')==REPO and repo.get('private') is True and
            repo.get('owner',{}).get('id')==user['id'] and not repo.get('fork'),
            'Repository owner or private visibility check failed.')
    if 'origin' not in git('remote').splitlines():
        git('remote','add','origin',URL)
    require(git('remote','get-url','--push','--all','origin')==URL,'Unexpected push URL.')
    git('push','--atomic','-u','origin','main','refs/tags/'+tag)
    require(api(API+'/commits/main')['sha']==git('rev-parse','main') and
            api(API+'/commits/'+tag)['sha']==commit, 'Remote revision check failed.')
    releases = api(API+'/releases?per_page=100')
    release = next((r for r in releases if r['tag_name']==tag),None)
    if not release:
        notes = git('show',commit+':CHANGELOG.md').split('## ',1)[-1].split('\n',1)[-1].split('\n## ',1)[0]
        release = api(API+'/releases','POST',{'tag_name':tag,'name':'TabZ '+tag+' for Windows',
                     'body':'Download **'+files[0].name+'** and extract it. Run **start-dashboard.cmd**.\n\n'+notes,
                     'prerelease':'-' in tag,'draft':True})
    endpoint = API+'/releases/'+str(release['id'])
    for f in files:
        asset = next((a for a in release['assets'] if a['name']==f.name),None)
        if not asset:
            require(release['draft'], 'Refusing to change an already published release.')
            asset = api(endpoint+'/assets?name='+f.name,'POST',asset=f)
        require(asset.get('state')=='uploaded' and asset.get('size')==f.stat().st_size
                and asset.get('digest')=='sha256:'+checksum(f), 'Asset verification failed for '+f.name)
    if release['draft']:
        release = api(endpoint,'PATCH',{'draft':False,'prerelease':'-' in tag})
    require(not release['draft'] and release['tag_name']==tag, 'Release still pending.')
    print('Verified:',release['html_url'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publish',action='store_true',help='Create or update the private GitHub repo and publish the verified tag.')
    parser.add_argument('--demo',action='store_true',help='Include the edited first beta recording.')
    args = parser.parse_args()
    ready = prepare(args.demo)
    if args.publish:
        publish(*ready)
    else:
        print('Local checks only. No files uploaded.')
