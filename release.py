"""Build from the committed client, with only the verified launcher and Python runtime added."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from ui import build_shell, webview_harness
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
INSTALL = Path('review/PokemonZ-Tabs-2.6.1/PokemonZ-Tabs-2.6.1')
BOT = INSTALL/'bot'
PYTHON = BOT/'python/python.exe'
LAUNCHER = INSTALL/'PokemonZTabs.exe'
ADAPTERS = {BOT/'python/Lib/site-packages'/name for name in ('hd.py', 'probe.py')}
RUNTIME_SHA = '6474e7636fe8e217c7679989e764468e2df33539f1160e2c21a6adab230cc48c'
LAUNCHER_SHA = 'b47099356c14eb8111ea497625f4393a40bd1e2102165d39b62a33f7650d49a1'


def runtime_files(root):
    paths = sorted((p.relative_to(root) for p in (root/BOT/'python').rglob('*')
                    if p.is_file() and p.suffix != '.pyc'), key=lambda p: p.as_posix())
    return [p for p in paths if p not in ADAPTERS] + [LAUNCHER]


def verify(paths, read):
    digest = hashlib.sha256()
    if LAUNCHER not in paths or hashlib.sha256(read(LAUNCHER)).hexdigest() != LAUNCHER_SHA:
        raise SystemExit('Launcher missing or changed. Use the matching Windows release ZIP.')
    for p in sorted(paths, key=lambda p: p.as_posix()):
        if p != LAUNCHER:
            digest.update(p.relative_to(BOT).as_posix().encode() + b'\x00' + hashlib.sha256(read(p)).digest())
    if digest.hexdigest() != RUNTIME_SHA:
        raise SystemExit('Runtime missing or changed. Restore from the matching Windows release ZIP.')


def restore(archive, root):
    # Reuse the release runtime without overwriting code, configuration or saved data.
    with ZipFile(archive) as z:
        entries = {}
        for name in z.namelist():
            p = Path(name)
            if p.is_absolute() or p.drive or '..' in p.parts or ':' in name or name.endswith('/'):
                continue
            if p == LAUNCHER or (p.is_relative_to(BOT/'python') and p not in ADAPTERS and p.suffix != '.pyc'):
                if p in entries:
                    raise SystemExit('Duplicate runtime entry.')
                entries[p] = name
        read = lambda p: z.read(entries[p])
        verify(entries, read)
        for p in entries:
            dest = root/p
            if not dest.resolve().is_relative_to(root) or (dest.exists() and dest.read_bytes() != read(p)):
                raise SystemExit(f'Cannot safely restore {p}. Use a clean checkout.')
        for p in entries:
            dest = root/p
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open('xb') as out:
                    out.write(read(p))
    print('Restored the matching runtime and launcher.')


def smoke(root):
    env = dict(os.environ, PZ_CLIENT='tabs', PYTHONNOUSERSITE='1')
    env.pop('PYTHONPATH', None)
    env.pop('PYTHONHOME', None)
    def run(directory, *args, engine=True):
        exe = root/PYTHON if engine else sys.executable
        subprocess.run([exe, '-B', '-s', *args], cwd=root/directory, env=env, check=True)
    run('ui', '-c', 'import dashboard, record_run; assert dashboard.INSTALL.joinpath("PokemonZTabs.exe").is_file()', engine=False)
    shell = root/'ui/host/TabZ.exe'
    if root==ROOT:
        (root/'dist').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root/'dist') as stage:
            build_shell.build(root, Path(stage))
            webview_harness.check(root,env,shell=Path(stage)/'TabZ.exe')
            webview_harness.check(root,env,'launcher',shell=Path(stage)/'TabZ.exe')
    else:
        webview_harness.check(root,env,shell=shell)
        webview_harness.check(root,env,'launcher',shell=shell)
    run('ui', '-c', 'import observe, level, tab_train, scipy; assert observe.BOT.joinpath("../world-routes/index.html").is_file()')
    run(BOT/'levels','-c','from move_index import index; i=index(); assert len(i.definitions)>=902 and i.fact(i.resolve("Secret Power"),"cooldown")==2')


def test(root):
    subprocess.run([sys.executable,'-B','issues.py','check'],cwd=root,check=True)
    subprocess.run([sys.executable,'-B','-m','unittest','test_issues'],cwd=root,check=True)
    verify(runtime_files(root), lambda p: (root/p).read_bytes())
    smoke(root)
    args = [sys.executable, '-B', root/'ui/isolation.py', 'tests', root/PYTHON]
    env = dict(os.environ, PZ_CLIENT='tabs')
    subprocess.run(args, cwd=root/'ui', check=True, env=env)
    # These two groups share nothing and take ten minutes each, so they run side by side. Each one's report stays in one piece.
    with tempfile.TemporaryFile() as first, tempfile.TemporaryFile() as second:
        runs = [(subprocess.Popen(args, cwd=root/BOT/folder, env=env, stdout=out, stderr=subprocess.STDOUT), out)
                for folder, out in (('level-run', first), ('levels', second))]
        codes = [run.wait() for run, _ in runs]
        for _, out in runs:
            out.seek(0)
            print(out.read().decode('utf-8', 'replace'), flush=True)
    if any(codes):
        raise subprocess.CalledProcessError(next(c for c in codes if c), args)


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def ship(path):
    if path.name.startswith('test_') or 'fixtures' in path.parts or path.name.startswith('fixture-'):
        return False
    if path.is_relative_to('ui'):
        return path.name=='client.html' or (path.suffix == '.py' and path.name not in {'build_shell.py','webview_harness.py'})
    if path.is_relative_to(INSTALL):
        return True
    return path.as_posix() in {'VERSION','CHANGELOG.md','start-dashboard.cmd','start-dashboard.ps1'}


def build():
    if git('status', '--porcelain'):
        raise SystemExit('Commit the reviewed changes first. The build always uses HEAD.')
    version = git('show', 'HEAD:VERSION').decode().strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[a-z0-9.]+)?', version):
        raise SystemExit('Invalid VERSION.')
    if git('tag','--list','v'+version):
        raise SystemExit('This version already has a tag. Keep its original ZIP and bump VERSION for a new build.')
    runtime = runtime_files(ROOT)
    verify(runtime, lambda p: (ROOT/p).read_bytes())
    dist = ROOT/'dist'
    dist.mkdir(exist_ok=True)
    output = dist/f'TabZ-v{version}-win64.zip'
    with tempfile.TemporaryDirectory(dir=dist) as temp:
        folder = Path(temp).resolve()
        browser_files=build_shell.build(ROOT,folder)
        package = folder/output.name
        with ZipFile(io.BytesIO(git('archive','--format=zip','HEAD'))) as source:
            with ZipFile(package, 'w', compression=ZIP_DEFLATED) as z:
                for item in source.infolist():
                    p = Path(item.filename)
                    if not item.is_dir() and ship(p):
                        if p in runtime:
                            raise SystemExit(f'Unexpected runtime file in Git: {p}')
                        z.writestr(item.filename, source.read(item))
                for p in runtime:
                    z.write(ROOT/p, p.as_posix())
                for p in browser_files:
                    z.write(p,'ui/host/'+p.name)
                z.writestr('START HERE.txt',source.read('ui/README.txt'))
                z.writestr('REVISION.txt', git('rev-parse','HEAD'))
            # Try the exact release first, then restore only developer files and test.
            check = folder/'test'
            with ZipFile(package) as z:
                z.extractall(check)
            smoke(check)
            for item in source.infolist():
                if not item.is_dir() and not ship(Path(item.filename)):
                    source.extract(item, check)
            test(check)
        package.replace(output)
    sha = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix('.zip.sha256').write_text(f'{sha}  {output.name}\n', encoding='ascii')
    print(f'Verified {output.name} ({output.stat().st_size:,} bytes)  {sha}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('test','build','restore','webview-test'))
    parser.add_argument('archive', type=Path, nargs='?')
    args = parser.parse_args()
    if args.command == 'restore':
        if not args.archive:
            parser.error('Provide a TabZ Windows ZIP.')
        restore(args.archive, ROOT)
    elif args.command == 'test':
        test(ROOT)
    elif args.command == 'webview-test':
        import json
        (ROOT/'dist').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'dist') as stage:
            build_shell.build(ROOT,Path(stage))
            results=webview_harness.qualify(ROOT,Path(stage)/'TabZ.exe')
        (ROOT/'dist/webview-trials.json').write_text(json.dumps(results,indent=2),encoding="utf8")
    else:
        build()
