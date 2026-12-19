"""Least disk space for pictures: every capture gets one line of facts in captures.md, and only the newest few pictures are kept.

  note(path, im)  one line in captures.md (time, picture, map, health, last battle-log line)
  sweep()         keep the newest KEEP generated pictures in each watched folder; older ones go (to the Recycle Bin when bin=True)
A generated picture has a run of 6+ digits in its name (a timestamp) or sits in sprites/unknown. Named reference pictures are never touched."""
import os, re, time, json
from pathlib import Path
B = Path(__file__).resolve().parent
MD = B / "captures.md"
KEEP = 60
FOLDERS = [B, B.parent / "levels", B / "sprites" / "unknown"]      # forest-rec is a fixed set of recorded fights: left alone
STAMP = re.compile(r"\d{6,}")
_last = [0.0]

def note(path, im=None, **extra):
    hud = (getattr(im, "info", {}) or {}).get("hud", {}) if im is not None else {}
    log = hud.get("log"); log = log[-1] if isinstance(log, list) and log else (log or "")
    bits = [time.strftime("%Y-%m-%d %H:%M:%S"), Path(path).name]
    for k in ("map", "health", "pp", "mp", "level"):
        if hud.get(k) not in (None, ""): bits.append(f"{k} {hud[k]}")
    if log: bits.append(f"log: {str(log)[:80]}")
    bits += [f"{k} {v}" for k, v in extra.items()]
    try:
        if MD.exists() and MD.stat().st_size > 2_000_000:      # the notes cycle too: keep the newest half
            lines = MD.read_text(encoding="utf8").splitlines(); MD.write_text("\n".join(lines[:2] + lines[-len(lines) // 2:]) + "\n", encoding="utf8")
        if not MD.exists(): MD.write_text("# Captured pictures\n\nOne line per picture the bots took. Only the newest pictures are kept on disk.\n", encoding="utf8")
        with MD.open("a", encoding="utf8") as f: f.write("- " + " | ".join(map(str, bits)) + "\n")
    except OSError: pass

def generated(folder):
    if not folder.is_dir(): return []
    every = folder.name == "unknown"
    return [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".bmp") and (every or STAMP.search(p.stem))]

def _bin(paths):
    """Send to the Recycle Bin (one PowerShell call), so nothing is lost for good by mistake."""
    import subprocess, tempfile
    lst = Path(tempfile.gettempdir()) / f"capstore-{os.getpid()}.txt"; lst.write_text("\n".join(map(str, paths)), encoding="utf8")
    ps = ("Add-Type -AssemblyName Microsoft.VisualBasic; Get-Content -LiteralPath '%s' -Encoding UTF8 | ForEach-Object { "
          "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($_,'OnlyErrorDialogs','SendToRecycleBin') }" % lst)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000); lst.unlink(missing_ok=True)

def sweep(keep=KEEP, bin=False, every=300):
    """Delete all but the newest `keep` generated pictures in each folder. At most once every `every` seconds."""
    if time.time() - _last[0] < every: return 0
    _last[0] = time.time(); gone = []
    for d in FOLDERS:
        files = sorted(generated(d), key=lambda p: p.stat().st_mtime, reverse=True)
        gone += files[keep:]
    if not gone: return 0
    if bin: _bin(gone)
    else:
        for p in gone:
            try: p.unlink()
            except OSError: pass
    return len(gone)

if __name__ == "__main__":
    import sys
    print(sweep(bin="--bin" in sys.argv, every=0), "pictures removed")
