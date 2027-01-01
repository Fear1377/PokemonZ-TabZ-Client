"""Exercise a local sign-in page inside the same child job as BYOND."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
import uuid

import build_shell
import game_port


# The outer dashboard can render successfully even when the game's job
# prevents WebView2's renderer from starting. No account or network required.
FIXTURE = r"""
using System;
using System.IO;
using System.Windows.Forms;
using Microsoft.Web.WebView2.WinForms;

class TestStartup {
    [STAThread] static void Main() {
        string profile = Path.Combine(Environment.CurrentDirectory, "profile");
        Environment.SetEnvironmentVariable("WEBVIEW2_USER_DATA_FOLDER", profile);
        var form = new Form {
            Text = "BYOND: Your Game Is Starting",
            ClientSize = new System.Drawing.Size(700, 550)
        };
        var view = new WebView2 { Dock = DockStyle.Fill };
        form.Controls.Add(view);
        form.Shown += async (sender, e) => {
            try {
                await view.EnsureCoreWebView2Async();
                view.CoreWebView2.Settings.IsPasswordAutosaveEnabled = false;
                view.CoreWebView2.ProcessFailed += (s, d) =>
                    File.WriteAllText("error.txt", d.ProcessFailedKind.ToString());
                view.CoreWebView2.NavigateToString(@"
                    <style>
                      body {background:#005799}
                      input,button {position:absolute;left:10%;width:40%;height:12%}
                    </style>
                    <form autocomplete=off>
                      <input aria-label=Name style='top:10%' id=n>
                      <input aria-label=Code style='top:30%' id=p type=password>
                      <button style='top:50%'>Continue</button>
                    </form>
                    <script>
                      const color = c => document.body.style.background = c;
                      n.onfocus = () => color('#014488');
                      n.oninput = () => color(n.value === 'demo' ? '#024488' : '#444444');
                      n.onkeydown = e => {
                        if(e.key === 'Tab' && e.shiftKey) { e.preventDefault(); color('#054488'); }
                      };
                      p.onfocus = () => color('#034488');
                      p.oninput = () => color(p.value === 'A7!' ? '#044488' : '#444444');
                      document.forms[0].onsubmit = e => {
                        e.preventDefault();
                        if(n.value === 'demo' && p.value === 'A7!') color('#007733');
                      };
                    </script>");
            } catch(Exception ex) { File.WriteAllText("error.txt", ex.GetType().Name); }
        };
        Application.Run(form);
    }
}
"""


def compile_fixture(folder):
    host = Path(__file__).resolve().parent / "host"
    if not (host / "WebView2Loader.dll").is_file():
        # In a clean checkout release.py compiles the dashboard in a temp dir.
        build_shell.build(out=folder)
    else:
        for name in (*build_shell.LIBS, "WebView2Loader.dll"):
            shutil.copyfile(host / name, folder / name)
    (folder / "TestStartup.cs").write_text(FIXTURE, encoding="ascii")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([compiler, "/nologo", "/platform:x64", "/target:winexe",
                    "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                    *("/r:" + name for name in build_shell.LIBS), "TestStartup.cs"],
                   cwd=folder, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return folder / "TestStartup.exe"


class GameWebView(unittest.TestCase):
    def test_startup_form_through_game_job_and_frame_relay(self):
        # Windows adds the modifier keys of the real keyboard to every key. While somebody held one in another program, typed letters
        # went missing (2026-12-27). So the whole form is tried again, and every failed try is printed: a real defect fails all six.
        for left in range(5, -1, -1):
            try:
                return self.fill_in_the_form()
            except AssertionError as error:
                if not left:
                    raise
                print("startup form failed, trying again:", error, flush=True)
                self.doCleanups()
                time.sleep(2)

    def fill_in_the_form(self):
        game_port.verify()
        temp = tempfile.TemporaryDirectory()
        folder = Path(temp.name)

        def cleanup():
            # Renderer descendants can release profile locks just after job close.
            for _ in range(30):
                try:
                    temp.cleanup()
                    return
                except PermissionError:
                    time.sleep(.1)
            temp.cleanup()

        self.addCleanup(cleanup)
        exe = compile_fixture(folder)
        port = game_port.Port("Local\\TabZView_" + uuid.uuid4().hex, exe, lambda *a, **k: None)
        port.prepare_address = False      # a stand-in, so the real launcher's settings stay as they are
        self.addCleanup(port.close)
        port.open()
        page = port.surface.page

        def expect(color, stage, timeout=4, other=None):
            # Read the displayed frame, never the DOM or the user's screen.
            until = time.monotonic() + timeout
            pixel = None
            while time.monotonic() < until:
                if (folder / "error.txt").exists():
                    self.fail((folder / "error.txt").read_text())
                seq, w, h, token = struct.unpack_from("<IIII", page)
                if seq and not seq % 2 and (w, h, token) == (700, 550, port.token):
                    offset = game_port.HEADER + 4 * (w * 275 + 620)
                    pixel = page[offset:offset + 3][::-1].hex()
                    if pixel in (color, other) and struct.unpack_from("<I", page)[0] == seq:
                        return pixel
                time.sleep(.04)
            self.fail(f"{stage} expected #{color}, saw {pixel}")

        def click(y):
            for event in (0x201, 0x202):
                port.input(dict(token=port.token, event=event, x=180, y=y), None)

        def type_text(value):
            for ch in value:
                port.input(dict(token=port.token, event=0x102, key=ord(ch)), None)

        def press(key):
            for event in (0x100, 0x101):
                port.input(dict(token=port.token, event=event, key=key), None)

        expect("005799", "initial rendering", 12)
        click(88)
        expect("014488", "name focus")
        type_text("demx")
        expect("444444", "partial entry")
        press(8)  # Correct the typo using Backspace.
        type_text("o")
        expect("024488", "name entry")
        press(9)  # Tab to the next field.
        # Shift held on the real keyboard would turn Tab around, and it stayed held for a minute (2026-12-27, three builds). The page
        # reports exactly that, and only then is the field clicked instead.
        if expect("034488", "password focus", other="054488") == "054488":
            print("Shift is held on the real keyboard: Tab arrived, clicking the next field", flush=True)
            click(198)
            expect("034488", "password focus by click")
        type_text("A7!")
        expect("044488", "password entry")
        click(308)
        expect("007733", "local submit")
