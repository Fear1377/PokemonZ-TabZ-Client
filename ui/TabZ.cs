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
    protected override bool ShowWithoutActivation {get{return test;}}
    sealed class TestWindow : Form {
        protected override bool ShowWithoutActivation {get{return true;}}
    }
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out Box rect);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h, out Box rect);
    [DllImport("user32.dll")] static extern bool IsWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsZoomed(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int mode);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool FlashWindow(IntPtr h,bool invert);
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
    WebView2 web;
    CoreWebView2Environment environment;
    EventHandler<CoreWebView2WebMessageReceivedEventArgs> messageHandler;
    EventHandler<CoreWebView2ProcessFailedEventArgs> failureHandler;
    readonly Timer limit=new Timer();
    static readonly string diagnostics=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"TabZ","Diagnostics");
    readonly Stopwatch clock=Stopwatch.StartNew();
    readonly string runId,fault;
    readonly System.Collections.Generic.HashSet<int> processes=new System.Collections.Generic.HashSet<int>();
    string stage="created",runtime="";
    int generation,controllerPid;
    bool failed,booted,recovering,recoveryQueued,autoAvailable=true;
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
        Guid id;
        if(!test || !Guid.TryParseExact(Environment.GetEnvironmentVariable("TABZ_TEST_ID"),"N",out id))id=Guid.NewGuid();
        runId=id.ToString("N");fault=test?Environment.GetEnvironmentVariable("TABZ_TEST_FAULT")??"":"";
        Text=test?"TabZ test "+runId:title;
        Stage("created");
        BackColor=Color.FromArgb(13,20,29);
        StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.None;
        var area=Screen.PrimaryScreen.WorkingArea;
        ClientSize=new Size(Math.Min(area.Width-18,1364),Math.Min(area.Height-48,850));
        MinimumSize=new Size(Math.Min(area.Width,1000),Math.Min(area.Height,736));
        if (area.Width<1370 || area.Height<898) WindowState=FormWindowState.Maximized;
        if(test){ShowInTaskbar=false;Opacity=0;}
        clip.BackColor=BackColor;
        clip.Visible=false;
        Controls.Add(clip);
        timer.Tick+=(s,e)=>{try{Sync();}catch(Exception ex){problem=ex.Message;SendDock();}};
        Shown+=Init;
        FormClosing+=OnClosing;
    }
    void TraceEvent(string kind,string failure="",int? exitCode=null) {
        var row=json.Serialize(new {utc=DateTime.UtcNow.ToString("o"),host_pid=Process.GetCurrentProcess().Id,
            run=runId,mode=test?"test":"live",elapsed_ms=clock.ElapsedMilliseconds,runtime=runtime,
            stage=stage,generation=generation,controller_pid=controllerPid,processes=processes.ToArray(),
            @event=kind,failure=failure,code=exitCode});
        try {
            Directory.CreateDirectory(diagnostics);
            File.AppendAllText(Path.Combine(diagnostics,runId+".jsonl"),row+Environment.NewLine,new UTF8Encoding(false));
        } catch(IOException){} catch(UnauthorizedAccessException){}
    }
    void Stage(string name) {stage=name;TraceEvent("stage");}
    bool Valid(int ticket) {return !closing && !failed && !IsDisposed && generation==ticket;}
    void Later(Action action) {
        if(closing || !IsHandleCreated)return;
        try {BeginInvoke((Action)(()=>{if(!closing && !IsDisposed)action();}));}
        catch(InvalidOperationException){}
    }
    void WatchProcesses(CoreWebView2Environment env) {
        if(env!=environment || closing)return;
        try {
            bool changed=false;
            foreach(var p in env.GetProcessInfos())changed|=processes.Add(p.ProcessId);
            if(changed)TraceEvent("processes");
        } catch(Exception){/* A failed environment can already be unavailable. */}
    }
    void Init(object sender,EventArgs e) {
        limit.Tick+=(s,a)=>{limit.Stop();Fail("startup-timeout");};
        BeginView(false,false);
    }
    void DisposeView() {
        var retired=web;
        web=null;
        if(environment!=null){
            try {environment.ProcessInfosChanged-=ProcessChange;}catch(Exception){}
            environment=null;
        }
        if(retired!=null) {
            Controls.Remove(retired);
            try {retired.Dispose();}catch(Exception){TraceEvent("dispose","dispose-error");}
        }
    }
    void ProcessChange(object sender,object args) {
        if(sender==environment)WatchProcesses(environment);
    }
    async void BeginView(bool recovery,bool reload) {
        int ticket=++generation;
        ready=booted=false;recovering=recovery;
        previous="";routes=false;
        timer.Stop();limit.Stop();
        limit.Interval=test && fault=="init-hang"?750:18000;limit.Start();
        try {
            Stage(recovery?"recovering":"initializing");
            if(test && fault=="init-error")throw new InvalidOperationException();
            if(test && fault=="init-hang")return;
            if(recovery && fault=="failed-recovery")throw new InvalidOperationException();
            if(!reload){
                DisposeView();
                web=new WebView2 {Dock=DockStyle.Fill,DefaultBackgroundColor=BackColor};
                Controls.Add(web);clip.BringToFront();
                var profile=test?Path.Combine(Path.GetTempPath(),"TabZ-test-"+runId):
                    Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"TabZ","Browser");
                if(test) {
                    if(Environment.GetEnvironmentVariable("TABZ_TEST_PROFILE")!=null &&
                        !String.Equals(profile,Environment.GetEnvironmentVariable("TABZ_TEST_PROFILE"),StringComparison.OrdinalIgnoreCase))
                        throw new InvalidOperationException("Profile mismatch");
                    Environment.SetEnvironmentVariable("WEBVIEW2_USER_DATA_FOLDER",profile);
                    Directory.CreateDirectory(profile);
                }
                Stage("profile");
                var env=await CoreWebView2Environment.CreateAsync(null,profile);
                if(!Valid(ticket))return;
                environment=env;
                runtime=env.BrowserVersionString;
                if(test && !String.Equals(Path.GetFullPath(env.UserDataFolder).TrimEnd('\\'),Path.GetFullPath(profile).TrimEnd('\\'),StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("Profile isolation failed");
                if(test)Stage("isolated");
                env.ProcessInfosChanged+=ProcessChange;
                Stage("environment");
                await web.EnsureCoreWebView2Async(env);
                if(!Valid(ticket))return;
                var c=web.CoreWebView2;
                processes.Add((int)c.BrowserProcessId);
                WatchProcesses(env);
                Stage("view");
                c.Settings.AreDevToolsEnabled=false;
                c.Settings.AreDefaultContextMenusEnabled=false;
                c.Settings.IsZoomControlEnabled=false;
                c.Settings.AreBrowserAcceleratorKeysEnabled=false;
                c.Settings.IsStatusBarEnabled=false;
                c.Settings.AreHostObjectsAllowed=false;
                c.Settings.IsPasswordAutosaveEnabled=false;
                c.Settings.IsGeneralAutofillEnabled=false;
                c.SetVirtualHostNameToFolderMapping("routes.tabz.invalid",Path.Combine(install,"world-routes"),CoreWebView2HostResourceAccessKind.DenyCors);
                c.NavigationStarting+=(s,a)=>{if(a.Uri!="about:blank" && !a.Uri.StartsWith("data:text/html")) a.Cancel=true;};
                c.NewWindowRequested+=(s,a)=>{a.Handled=true;};
                c.PermissionRequested+=(s,a)=>{a.State=CoreWebView2PermissionState.Deny;};
            }
            var core=web.CoreWebView2;
            if(reload){
                core.WebMessageReceived-=messageHandler;
                core.ProcessFailed-=failureHandler;
            }
            messageHandler=(s,a)=>{if(Valid(ticket) && a.Source=="about:blank") Receive(a.WebMessageAsJson);};
            failureHandler=(s,a)=>{
                if(!Valid(ticket))return;
                int? exit=null;
                try{exit=a.ExitCode;}catch(Exception){}
                Loss(a.ProcessFailedKind,ticket,exit);
            };
            core.WebMessageReceived+=messageHandler;
            core.ProcessFailed+=failureHandler;
            // Reload the local document, never a potentially stale browser history entry.
            core.NavigateToString(File.ReadAllText(Path.Combine(root,@"ui\client.html")));
            Stage("navigation");
        } catch(Exception ex){if(Valid(ticket))Fail("init-"+ex.GetType().Name,ex.HResult);}
    }
    void Suspend() {
        timer.Stop();ready=booted=false;
        if(controller==null)return;
        try {controller.StandardInput.WriteLine("{\"op\":\"suspend\"}");}
        catch(Exception){try {controller.StandardInput.Close();}catch(Exception){}}
    }
    void Loss(CoreWebView2ProcessFailedKind kind,int ticket,int? code) {
        if(!Valid(ticket))return;
        TraceEvent("process-failed",kind.ToString(),code);
        bool browser=kind==CoreWebView2ProcessFailedKind.BrowserProcessExited;
        bool renderer=kind==CoreWebView2ProcessFailedKind.RenderProcessExited ||
                      kind==CoreWebView2ProcessFailedKind.RenderProcessUnresponsive;
        if(!browser && !renderer)return;
        if(recoveryQueued)return;
        Suspend();
        if(recovering || !autoAvailable){Fail("recovery-exhausted");return;}
        autoAvailable=false;recoveryQueued=true;
        Later(()=>{
            if(!Valid(ticket))return;
            recoveryQueued=false;
            BeginView(true,renderer);
        });
    }
    void Fail(string reason,int? code=null) {
        if(closing || failed)return;
        failed=true;
        limit.Stop();
        Suspend();
        TraceEvent("failed",reason,code);
        Later(()=>{
            Detach();
            bool detached=!Attached;
            form=game=Zero;clip.Visible=false;
            DisposeView();
            if(test){
                TraceEvent(detached?"manual-control":"detach-failed");
                Console.Error.WriteLine("TabZ: "+reason);
                Environment.ExitCode=1;Close();return;
            }
            if(GetForegroundWindow()!=Handle){
                Text=title+"  |  Training stopped";
                FlashWindow(Handle,true);
                EventHandler retry=null;
                retry=(s,e)=>{Activated-=retry;Text=title;Later(ShowRecovery);};
                Activated+=retry;
                return;
            }
            ShowRecovery();
        });
    }
    void ShowRecovery(){
            if(closing || !failed)return;
            var choice=MessageBox.Show(this,
                "TabZ stopped training and returned control to you. The game was left open.\n\n"+
                "Retry the dashboard or cancel to close TabZ.\n\nDiagnostics: "+diagnostics,
                "TabZ dashboard unavailable",MessageBoxButtons.RetryCancel,MessageBoxIcon.Warning);
            if(choice==DialogResult.Retry){
                failed=recoveryQueued=false;autoAvailable=true;
                if(controller!=null && controller.HasExited){controller.Dispose();controller=null;}
                BeginView(true,false);
            } else {Environment.ExitCode=1;Close();}
    }
    void Backend() {
        var python=Environment.GetEnvironmentVariable("TABZ_PYTHON");
        if(String.IsNullOrEmpty(python)) python="python.exe";
        var p=new ProcessStartInfo(python,"-B -s -u ui/dashboard.py --shell="+Handle.ToInt64()+(test?" --fixture":"")){
            WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
        p.EnvironmentVariables["PYTHONIOENCODING"]="utf-8";
        var proc=new Process {StartInfo=p,EnableRaisingEvents=true};
        controller=proc;
        proc.OutputDataReceived+=(s,e)=>{
            if(e.Data!=null) Later(()=>{
                if(proc!=controller || failed || !booted || recoveryQueued)return;
                try {
                    var row=json.Deserialize<System.Collections.Generic.Dictionary<string,object>>(e.Data);
                    if((string)row["kind"]=="config"){
                        if(Convert.ToInt32(row["generation"])!=generation)return;
                        Stage("controller");
                    }
                    web.CoreWebView2.PostWebMessageAsJson(e.Data);
                } catch(Exception ex){Fail("bridge-"+ex.GetType().Name,ex.HResult);}
            });
        };
        proc.ErrorDataReceived+=(s,e)=>{if(test && e.Data!=null)Console.Error.WriteLine("TabZ: controller stderr");};
        proc.Exited+=(s,e)=>Later(()=>{if(controller==proc && !failed)Fail("controller-exited",proc.ExitCode);});
        proc.Start();controllerPid=proc.Id;
        proc.BeginOutputReadLine();proc.BeginErrorReadLine();
    }
    protected override bool ProcessCmdKey(ref Message msg,Keys keyData) {
        if(keyData==Keys.F8 && controller!=null) {
            try{controller.StandardInput.WriteLine(json.Serialize(new {op="stop",generation=generation}));}
            catch(Exception){Fail("stop-failed");}
            return true;
        }
        return base.ProcessCmdKey(ref msg,keyData);
    }
    void Receive(string text) {
        if(closing || failed || recoveryQueued || text.Length>4096)return;
        try {
            var msg=json.Deserialize<System.Collections.Generic.Dictionary<string,object>>(text);
            string op=(string)msg["op"];
            if(op=="ready") {
                if(booted)return;
                booted=true;
                Stage("document");
                if(controller==null)Backend();
                controller.StandardInput.WriteLine(json.Serialize(new {op="hello",generation=generation,recovery=recovering}));
                return;
            }
            if(op=="bridgeReady" && booted && !ready && Convert.ToInt32(msg["generation"])==generation){
                if(!(bool)msg["restored"])throw new InvalidOperationException();
                ready=true;limit.Stop();
                Stage(recovering?"restored":"connected");
                recovering=false;
                SendDock();timer.Start();
                if(test && !testing){testing=true;Verify();}
                return;
            }
            if(op=="layout"){
                slot=new Rectangle(Convert.ToInt32(msg["x"]),Convert.ToInt32(msg["y"]),Convert.ToInt32(msg["w"]),Convert.ToInt32(msg["h"]));
                Place();return;
            }
            if(!ready || Convert.ToInt32(msg["generation"])!=generation)return;
            if(op=="routes"){routes=(bool)msg["open"];Place();return;}
            if(op=="menu"){menu=!menu;Place();SendDock();return;}
            if(op=="open"){if(!test)Open();return;}
            if(op=="start" && (test || !Attached || game==Zero || routes || menu))return;
            if(op=="start")autoAvailable=true;
            if(op=="start" || op=="pause" || op=="stop" || op=="locks" || op=="reconnect" || op=="settings")
                controller.StandardInput.WriteLine(System.Text.RegularExpressions.Regex.Replace(text,@"[^\u0000-\u007F]",
                    m=>"\\u"+((int)m.Value[0]).ToString("x4")));
        } catch(Exception ex){Fail("message-"+ex.GetType().Name,ex.HResult);}
    }
    void SendDock() {
        if(!ready || closing)return;
        var value=json.Serialize(new {kind="dock",version=version,attached=Attached,game=game!=Zero,
            menu=menu,busy=launchWait>0,issue=problem});
        if(previous!=value){
            try {web.CoreWebView2.PostWebMessageAsJson(value);previous=value;}
            catch(Exception){Loss(CoreWebView2ProcessFailedKind.BrowserProcessExited,generation,null);}
        }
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
        if(maximized || IsIconic(h))ShowWindow(h,4);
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
        ShowWindow(form,8);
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
                    Stage("fixture");
                    if(fault=="renderer" || fault=="browser" || fault=="failed-recovery"){
                        var prior=generation;
                        var pid=controllerPid;
                        await web.CoreWebView2.ExecuteScriptAsync("fields[0].selectedIndex=1;settings()");
                        await System.Threading.Tasks.Task.Delay(150);
                        var kind=fault=="browser"?CoreWebView2ProcessFailedKind.BrowserProcessExited:CoreWebView2ProcessFailedKind.RenderProcessExited;
                        Loss(kind,prior,null);Loss(kind,prior,null);
                        for(int i=0;i<240 && !ready && !failed;i++)await System.Threading.Tasks.Task.Delay(75);
                        if(failed || closing)return;
                        if(!ready || generation!=prior+1 || pid!=controllerPid || !Attached)throw new Exception("Recovery failed");
                        if(await web.CoreWebView2.ExecuteScriptAsync("fields[0].selectedIndex===1 && state.paused===true && !state.active && !state.keys && !state.mouse")!="true")
                            throw new Exception("State recovery failed");
                        Stage("recovery-checked");
                    }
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
                    else if(!fixture.HasExited)fixture.CloseMainWindow();
                    form=game=Zero;
                }
            }
            Stage("verified");Environment.ExitCode=0;Close();
        } catch(Exception ex){Fail("fixture-"+ex.GetType().Name,ex.HResult);}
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
        closing=true;limit.Stop();Suspend();
        if(controller!=null)try{controller.StandardInput.Close();}catch{}
        Detach();
        if(endGame && Pid(form)==launcherPid)PostMessage(form,0x10,Zero,Zero);
        DisposeView();
        TraceEvent("closed","",Environment.ExitCode);
    }
    [STAThread]
    static void Main(string[] args) {
        if(args.Contains("--contained") && (!args.Contains("--self-test") || Console.ReadLine()!="GO")){
            Environment.ExitCode=2;return;
        }
        SetProcessDPIAware();
        if(args.Contains("--fixture")){
            using(var fixture=new TestWindow {Opacity=0,ShowInTaskbar=false,Size=new Size(1040,740)}){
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
                    if(h!=Zero && proc.MainWindowTitle.StartsWith(title)){if(IsIconic(h))ShowWindow(h,4);FlashWindow(h,true);break;}
                }
                return;
            }
            Application.EnableVisualStyles();
            Application.Run(new TabZ(test));
        }
    }
}
