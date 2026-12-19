"""Build the WebView2 desktop host with Windows' .NET Framework compiler."""
import hashlib
import os
from pathlib import Path
import subprocess
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent.parent
SDK = "1.0.2903.40"
DIGEST = "ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74"
URL = f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{SDK}/microsoft.web.webview2.{SDK}.nupkg"
LIBS = ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll")
FILES = (*LIBS, "WebView2Loader.dll", "LICENSE.txt", "TabZ.exe")


def build(root=ROOT, out=None):
    sdk = root/"dist/webview2-sdk.zip"
    if not sdk.exists():
        sdk.parent.mkdir(exist_ok=True)
        with urllib.request.urlopen(URL, timeout=30) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != DIGEST:
            raise RuntimeError("WebView2 SDK download failed verification.")
        sdk.write_bytes(data)
    if hashlib.sha256(sdk.read_bytes()).hexdigest() != DIGEST:
        raise RuntimeError("Check the pinned WebView2 SDK in dist.")
    out = out or root/"ui/host"
    out.mkdir(exist_ok=True,parents=True)
    with zipfile.ZipFile(sdk) as pkg:
        for name in [*("lib/net462/"+dll for dll in LIBS), "runtimes/win-x64/native/WebView2Loader.dll", "LICENSE.txt"]:
            data=pkg.read(name)
            target=out/Path(name).name
            if not target.exists() or target.read_bytes()!=data:
                target.write_bytes(data)
    compiler = Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([compiler,"/nologo","/platform:x64","/target:winexe","/optimize+","/codepage:65001",
        "/out:TabZ.exe","/r:System.Windows.Forms.dll","/r:System.Drawing.dll","/r:System.Web.Extensions.dll",
        *("/r:"+dll for dll in LIBS),root/"ui/TabZ.cs"],cwd=out,check=True)
    return [out/f for f in FILES]


if __name__ == "__main__":
    build()
