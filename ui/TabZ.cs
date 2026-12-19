using System;
using System.Linq;
using System.Text;
using System.IO;
using System.Drawing;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Web.WebView2.Core;

sealed class TabZ : Form {
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out Box rect);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h, out Box rect);
    [DllImport("user32.dll")] static extern bool IsWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsZoomed(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int mode);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h, int mode);
    [DllImport("user32.dll")] static extern IntPtr SetParent(IntPtr h, IntPtr parent);
    [DllImport("user32.dll",EntryPoint="GetWindowLongW")] static extern int GetLong(IntPtr h, int index);
    [DllImport("user32.dll",EntryPoint="SetWindowLongW")] static extern int SetLong(IntPtr h,int index,int bits);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h,IntPtr after,int x,int y,int w,int height,int flags);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h,int id,IntPtr w,IntPtr l);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out int pid);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h,StringBuilder s,int n);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr h, Visit visit,IntPtr data);
    delegate bool Visit(IntPtr h,IntPtr data);
    struct Box {
        public int x,y,r,b;
        public int Width {get{return r-x;}}
        public int Height {get{return b-y;}}
    }
    static readonly IntPtr Zero=IntPtr.Zero;
    static readonly string root=Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,@"..\.."));
    static readonly string install=Path.Combine(root,@"review\PokemonZ-Tabs-2.6.1\PokemonZ-Tabs-2.6.1");
    static readonly string version=File.ReadAllText(Path.Combine(root,"VERSION")).Trim();
    static readonly string title="TabZ "+version+"  |  Game";
    readonly WebView2 web=new WebView2();
    readonly Panel clip=new Panel();
    readonly JavaScriptSerializer json=new JavaScriptSerializer();
    readonly Timer timer=new Timer {Interval=200};
    readonly bool test;
    Process controller;
    int launcherPid, style, ext;
    IntPtr form,game;
    Box saved;
    bool maximized, menu, routes, ready, closing, testing;
    Rectangle slot;
    string previous="";
    int launchWait;
    string problem="";
    static string Caption(IntPtr h) {
        var b=new StringBuilder(100); GetWindowText(h,b,b.Capacity); return b.ToString();
    }
    static int Pid(IntPtr h) {int pid;GetWindowThreadProcessId(h,out pid);return pid;}
    static string Binary(int pid) {
        try {using(var proc=Process.GetProcessById(pid)) return proc.MainModule.FileName;}
        catch{return "";}
    }
    bool Attached {get{return form!=Zero && IsWindow(form) && Pid(form)==launcherPid && GetAncestor(form,1)==clip.Handle;}}
    TabZ(bool selftest) {
        test=selftest;
        Text=title;
        BackColor=Color.FromArgb(13,20,29);
        StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.None;
        var area=Screen.PrimaryScreen.WorkingArea;
        ClientSize=new Size(Math.Min(area.Width-18,1364),Math.Min(area.Height-48,850));
        MinimumSize=new Size(Math.Min(area.Width,1000),Math.Min(area.Height,736));
        if (area.Width<1370 || area.Height<898) WindowState=FormWindowState.Maximized;
        if(test){ShowInTaskbar=false;Opacity=0;}
        web.Dock=DockStyle.Fill;
        web.DefaultBackgroundColor=BackColor;
        clip.BackColor=BackColor;
        clip.Visible=false;
        Controls.Add(web);Controls.Add(clip);clip.BringToFront();
        timer.Tick+=(s,e)=>{try{Sync();}catch(Exception ex){problem=ex.Message;SendDock();}};
        Shown+=Init;
        FormClosing+=OnClosing;
    }
    async void Init(object sender,EventArgs e) {
        try {
            var data=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"TabZ","Browser");
            var env=await CoreWebView2Environment.CreateAsync(null,data);
            await web.EnsureCoreWebView2Async(env);
            var core=web.CoreWebView2;
            core.Settings.AreDevToolsEnabled=false;
            core.Settings.AreDefaultContextMenusEnabled=false;
            core.Settings.IsZoomControlEnabled=false;
            core.Settings.AreBrowserAcceleratorKeysEnabled=false;
            core.Settings.IsStatusBarEnabled=false;
            core.Settings.AreHostObjectsAllowed=false;
            core.Settings.IsPasswordAutosaveEnabled=false;
            core.Settings.IsGeneralAutofillEnabled=false;
            core.SetVirtualHostNameToFolderMapping("routes.tabz.invalid",Path.Combine(install,"world-routes"),CoreWebView2HostResourceAccessKind.DenyCors);
            core.NavigationStarting+=(s,a)=>{if(a.Uri!="about:blank" && !a.Uri.StartsWith("data:text/html")) a.Cancel=true;};
            core.NewWindowRequested+=(s,a)=>{a.Handled=true;};
            core.PermissionRequested+=(s,a)=>{a.State=CoreWebView2PermissionState.Deny;};
            core.WebMessageReceived+=(s,a)=>{if(a.Source=="about:blank") Receive(a.WebMessageAsJson);};
            core.ProcessFailed+=(s,a)=>{if(a.ProcessFailedKind==CoreWebView2ProcessFailedKind.RenderProcessExited) Close();};
            core.NavigateToString(File.ReadAllText(Path.Combine(root,@"ui\client.html")));
            if(test) {
                var limit=new Timer {Interval=15000};
                limit.Tick+=(s,a)=>{limit.Stop();Fail("Browser startup timed out.");};limit.Start();
            }
        } catch(Exception ex) {Fail(ex.Message);}
    }
    void Fail(string text) {
        Environment.ExitCode=1;
        if(test) Console.Error.WriteLine(text);
        else MessageBox.Show(this,text,"TabZ",MessageBoxButtons.OK,MessageBoxIcon.Error);
        Close();
    }
    void Backend() {
        var python=Environment.GetEnvironmentVariable("TABZ_PYTHON");
        if(String.IsNullOrEmpty(python)) python="python.exe";
        var p=new ProcessStartInfo(python,"-B -s -u ui/dashboard.py --shell="+Handle.ToInt64()){
            WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
        p.EnvironmentVariables["PYTHONIOENCODING"]="utf-8";
        controller=new Process {StartInfo=p,EnableRaisingEvents=true};
        controller.OutputDataReceived+=(s,e)=>{
            if(e.Data!=null && !closing && IsHandleCreated) BeginInvoke((Action)(()=>{
                if(closing)return;
                web.CoreWebView2.PostWebMessageAsJson(e.Data);
                if(test && e.Data.Contains("\"config\"")) testing=true;
            }));
        };
        controller.ErrorDataReceived+=(s,e)=>{if(test && e.Data!=null) Console.Error.WriteLine(e.Data);};
        controller.Exited+=(s,e)=>{if(!closing && IsHandleCreated)BeginInvoke((Action)(()=>{if(!closing)Fail("TabZ controller stopped. Please reopen the dashboard.");}));};
        controller.Start();controller.BeginOutputReadLine();controller.BeginErrorReadLine();
    }
    void Receive(string text) {
        if(closing || text.Length>4096)return;
        try {
            var msg=json.Deserialize<System.Collections.Generic.Dictionary<string,object>>(text);
            string op=(string)msg["op"];
            if(op=="ready") {
                if(ready)return;
                ready=true;
                Backend();
                SendDock();timer.Start();return;
            }
            if(op=="tested" && test && testing){Verify();return;}
            if(op=="layout"){
                slot=new Rectangle(Convert.ToInt32(msg["x"]),Convert.ToInt32(msg["y"]),Convert.ToInt32(msg["w"]),Convert.ToInt32(msg["h"]));
                Place();return;
            }
            if(op=="routes"){routes=(bool)msg["open"];Place();return;}
            if(op=="menu"){menu=!menu;Place();SendDock();return;}
            if(op=="open"){if(!test)Open();return;}
            if(op=="start" && (!Attached || game==Zero || routes || menu))return;
            if(op=="start" || op=="pause" || op=="stop" || op=="locks" || op=="reconnect")
                controller.StandardInput.WriteLine(System.Text.RegularExpressions.Regex.Replace(text,@"[^\u0000-\u007F]",
                    m=>"\\u"+((int)m.Value[0]).ToString("x4")));
        } catch(Exception ex){problem=ex.Message; SendDock();}
    }
    void SendDock() {
        if(!ready || closing)return;
        var value=json.Serialize(new {kind="dock",version=version,attached=Attached,game=game!=Zero,
            menu=menu,busy=launchWait>0,issue=problem});
        if(previous!=value){web.CoreWebView2.PostWebMessageAsJson(value);previous=value;}
    }
    void Open() {
        if(Attached || launchWait>0)return;
        Sync();
        if(Attached || problem!="")return;
        var p=new ProcessStartInfo(Path.Combine(install,"PokemonZTabs.exe")){
            WorkingDirectory=install,UseShellExecute=false,WindowStyle=ProcessWindowStyle.Minimized};
        using(var launched=Process.Start(p))launchWait=100;
        SendDock();
    }
    void Sync() {
        if(test || closing || WindowState==FormWindowState.Minimized)return;
        if(form!=Zero && !Attached){clip.Visible=false;form=game=Zero;menu=false;}
        if(form==Zero) {
            if(launchWait>0)launchWait--;
            problem="";
            var candidates=Process.GetProcessesByName("PokemonZTabs")
                .Where(p=>p.MainWindowHandle!=Zero && p.MainWindowTitle=="PokemonZ Tabs").ToList();
            if(candidates.Count>1) problem="Several game windows are open. Keep one open and try again.";
            else if(candidates.Count==1) {
                var p=candidates[0];
                if(!String.Equals(Binary(p.Id),Path.Combine(install,"PokemonZTabs.exe"),StringComparison.OrdinalIgnoreCase))
                    problem="Another copy of PokémonZ Tabs is active. Close it to use this version.";
                else if(Process.GetProcessesByName("pythonw").Any(q=>q.MainWindowTitle.StartsWith("TabZ ") && q.MainWindowTitle.EndsWith("Game control")))
                    problem="Close the older TabZ dashboard first. Your game can stay open.";
                else Attach(p.MainWindowHandle,p.Id);
            }
            foreach(var proc in candidates)proc.Dispose();
        }
        if(Attached) {
            IntPtr found=Zero;
            EnumChildWindows(form,(h,d)=>{
                Box b;
                if(IsWindowVisible(h) && GetClientRect(h,out b) && b.Width==960 && b.Height==608
                    && Caption(h).Trim()=="Pokemon Z" && (h==game || String.Equals(Path.GetFileName(Binary(Pid(h))),"dreamseeker.exe",StringComparison.OrdinalIgnoreCase))) {
                    found=h;return false;
                }
                return true;
            },Zero);
            if(game!=found){game=found;menu=false;}
            Place();
        }
        SendDock();
    }
    void Attach(IntPtr h,int pid) {
        maximized=IsZoomed(h);
        if(maximized || IsIconic(h))ShowWindow(h,9);
        if(!GetWindowRect(h,out saved) || Pid(h)!=pid)return;
        style=GetLong(h,-16);ext=GetLong(h,-20);
        launcherPid=pid;form=h;
        SetLong(h,-16,(style & 0x7f30ffff & ~0x00040000)|0x40000000);
        SetLong(h,-20,ext & ~0x40000);
        SetParent(h,clip.Handle);
        if(!Attached){
            SetLong(h,-16,style);SetLong(h,-20,ext);form=Zero;
            problem="Could not dock this game. Run both apps with the same Windows permissions.";return;
        }
        launchWait=0;problem="";
        SetWindowPos(form,Zero,0,0,Math.Max(960,slot.Width),Math.Max(690,slot.Height),0x34);
        Place();
    }
    void Place() {
        if(!Attached || slot.Width<100 || slot.Height<100)return;
        bool showGame=game!=Zero && !menu;
        int w=showGame?960:Math.Max(960,slot.Width),h=showGame?608:Math.Max(690,slot.Height);
        int cw=Math.Min(slot.Width,w),ch=Math.Min(slot.Height,h);
        var rect=new Rectangle(slot.X+(slot.Width-cw)/2,slot.Y+(slot.Height-ch)/2,cw,ch);
        // Keep the window tree visible for capture while looking at the atlas.
        if(routes)rect.Location=new Point(-w-64,-h-64);
        if(clip.Bounds!=rect)clip.Bounds=rect;
        clip.Visible=true;clip.BringToFront();
        Box f,g;
        if(!GetWindowRect(form,out f))return;
        var origin=clip.PointToScreen(Point.Empty);
        if(showGame && GetWindowRect(game,out g)){
            int dx=g.x-origin.X,dy=g.y-origin.Y;
            if(dx!=0 || dy!=0)SetWindowPos(form,Zero,f.x-origin.X-dx,f.y-origin.Y-dy,0,0,0x15);
        } else if(f.x!=origin.X || f.y!=origin.Y || f.Width!=w || f.Height!=h)
            SetWindowPos(form,Zero,0,0,w,h,0x14);
    }
    void Detach() {
        if(!Attached)return;
        SetParent(form,Zero);SetLong(form,-16,style);SetLong(form,-20,ext);
        SetWindowPos(form,Zero,saved.x,saved.y,saved.Width,saved.Height,0x34);
        ShowWindow(form,maximized?3:8);
    }
    async void Verify() {
        try {
            await System.Threading.Tasks.Task.Delay(250);
            if(slot.Width<960 || slot.Height<608)throw new Exception("Game slot too small: "+slot);
            var capture=Environment.GetEnvironmentVariable("TABZ_TEST_SCREEN");
            if(!String.IsNullOrEmpty(capture))
                using(var image=File.Create(capture)) await web.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,image);
            using(var fixture=Process.Start(new ProcessStartInfo(Application.ExecutablePath,"--fixture"){
                    UseShellExecute=false,RedirectStandardOutput=true,CreateNoWindow=true})) {
                try {
                    var handles=(await fixture.StandardOutput.ReadLineAsync()).Split(' ');
                    var parent=new IntPtr(long.Parse(handles[0]));
                    if(Pid(parent)!=fixture.Id)throw new Exception("Wrong test process.");
                    Attach(parent,fixture.Id);
                    game=new IntPtr(long.Parse(handles[1]));Place();
                    Box actual;GetWindowRect(game,out actual);
                    var expected=PointToScreen(new Point(slot.X+(slot.Width-960)/2,slot.Y+(slot.Height-608)/2));
                    if(!Attached || actual.x!=expected.X || actual.y!=expected.Y)throw new Exception("Native game alignment failed.");
                    await web.CoreWebView2.ExecuteScriptAsync("document.getElementById('routes').click()");
                    await System.Threading.Tasks.Task.Delay(250);
                    if(!routes || clip.Right>=0)throw new Exception("Route page occluded.");
                    await web.CoreWebView2.ExecuteScriptAsync("document.getElementById('play').click()");
                    await System.Threading.Tasks.Task.Delay(200);
                    if(routes || clip.Left<0)throw new Exception("Game view not restored.");
                    Detach();
                    if(GetAncestor(parent,2)!=parent)throw new Exception("Could not restore the game.");
                } finally {
                    Detach();
                    if(Pid(form)==fixture.Id)PostMessage(form,0x10,Zero,Zero);
                    form=game=Zero;
                }
            }
            Environment.ExitCode=0;Close();
        } catch(Exception ex){Fail(ex.Message);}
    }
    void OnClosing(object sender,FormClosingEventArgs e) {
        if(closing)return;
        bool endGame=false;
        if(!test && Attached && e.CloseReason==CloseReason.UserClosing && Environment.ExitCode==0){
            var choice=MessageBox.Show(this,"Close the game too?\n\nYes closes the game. No keeps your session open in PokémonZ Tabs.",
                "Exit TabZ",MessageBoxButtons.YesNoCancel,MessageBoxIcon.Question,MessageBoxDefaultButton.Button3);
            if(choice==DialogResult.Cancel){e.Cancel=true;return;}
            endGame=choice==DialogResult.Yes;
        }
        closing=true;timer.Stop();
        if(controller!=null)try{controller.StandardInput.Close();}catch{}
        Detach();
        if(endGame && Pid(form)==launcherPid)PostMessage(form,0x10,Zero,Zero);
    }
    [STAThread]
    static void Main(string[] args) {
        SetProcessDPIAware();
        if(args.Contains("--fixture")){
            using(var fixture=new Form {Opacity=0,ShowInTaskbar=false,Size=new Size(1040,740)}){
                var panel=new Panel {Size=new Size(960,608),Location=new Point(26,68)};
                fixture.Controls.Add(panel);
                var limit=new Timer {Interval=15000};
                limit.Tick+=(s,e)=>fixture.Close();limit.Start();
                fixture.Shown+=(s,e)=>{Console.WriteLine(fixture.Handle+" "+panel.Handle);Console.Out.Flush();};
                Application.Run(fixture);
            }
            return;
        }
        bool test=args.Contains("--self-test"), first;
        using(var mutex=new System.Threading.Mutex(true,"Local\\TabZ-Browser"+(test?Guid.NewGuid().ToString():""),out first)){
            if(!first){
                foreach(var proc in Process.GetProcessesByName("TabZ")){
                    var h=proc.MainWindowHandle;
                    if(h!=Zero && proc.MainWindowTitle==title){if(IsIconic(h))ShowWindow(h,9);SetForegroundWindow(h);break;}
                }
                return;
            }
            Application.EnableVisualStyles();
            Application.Run(new TabZ(test));
        }
    }
}
