using System;
using System.Linq;
using System.Text;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Drawing.Imaging;
using System.Drawing;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Web.WebView2.Core;

sealed class TabZ : Form {
    protected override bool ShowWithoutActivation {get{return true;}}
    sealed class TestWindow : Form {
        protected override bool ShowWithoutActivation {get{return true;}}
    }
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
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
    sealed class GamePanel : Control {
        public GamePanel() {
            SetStyle(ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.Selectable,true);
            TabStop=true;
        }
        protected override bool IsInputKey(Keys key) {
            return (key & (Keys.Alt|Keys.Control))==Keys.None || base.IsInputKey(key);
        }
    }
    readonly GamePanel clip=new GamePanel();
    readonly JavaScriptSerializer json=new JavaScriptSerializer();
    readonly Timer timer=new Timer {Interval=65};
    readonly bool test;
    Process controller;
    bool attached,game,menu,routes,ready,closing,testing,busy;
    Rectangle slot;
    string problem="";
    string channel="TabZView_"+Guid.NewGuid().ToString("N");
    MemoryMappedFile mapping;
    MemoryMappedViewAccessor pixels;
    Bitmap frame;
    byte[] buffer;
    int sequence,token,newsToken;
    long lastFrame;
    bool Attached {get{return attached;}}
    void UpdateFrame() {
        if(!Attached || pixels==null || routes || WindowState==FormWindowState.Minimized)return;
        int seq=pixels.ReadInt32(0);
        if(seq==sequence) {
            if(clock.ElapsedMilliseconds-lastFrame>2500 && clip.Visible){
                clip.BackColor=Color.FromArgb(13,20,29);clip.Invalidate();
            }
            return;
        }
        if(seq==0 || (seq&1)!=0)return;
        int width=pixels.ReadInt32(4),height=pixels.ReadInt32(8),key=pixels.ReadInt32(12);
        if(width<1 || height<1 || width>1920 || height>1200)return;
        int length=width*height*4;
        if(buffer==null || buffer.Length!=length)buffer=new byte[length];
        pixels.ReadArray(32,buffer,0,length);
        System.Threading.Thread.MemoryBarrier();
        if(pixels.ReadInt32(0)!=seq)return;
        if(frame==null || frame.Width!=width || frame.Height!=height){
            if(frame!=null)frame.Dispose();
            frame=new Bitmap(width,height,PixelFormat.Format32bppRgb);
        }
        var data=frame.LockBits(new Rectangle(0,0,width,height),ImageLockMode.WriteOnly,PixelFormat.Format32bppRgb);
        try{Marshal.Copy(buffer,0,data.Scan0,length);}finally{frame.UnlockBits(data);}
        token=key;sequence=seq;lastFrame=clock.ElapsedMilliseconds;
        Place();clip.Invalidate();
    }
    void Place(){
        if(!Attached || frame==null || routes || slot.Width<50 || slot.Height<50){clip.Visible=false;return;}
        double scale=Math.Min(1,Math.Min(slot.Width/(double)frame.Width,slot.Height/(double)frame.Height));
        int w=Math.Max(1,(int)(frame.Width*scale)),h=Math.Max(1,(int)(frame.Height*scale));
        var rect=new Rectangle(slot.X+(slot.Width-w)/2,slot.Y+(slot.Height-h)/2,w,h);
        if(clip.Bounds!=rect)clip.Bounds=rect;
        if(!clip.Visible){clip.Visible=true;clip.BringToFront();}
    }
    void Command(object value) {
        if(controller!=null && !closing)try {controller.StandardInput.WriteLine(json.Serialize(value));}
        catch(Exception){Fail("pipe-closed");}
    }
    void ReleaseLocal(){
        if(ready && attached)Command(new {op="input",generation=generation,@event="release"});
    }
    void Relay(int code,int key,int x,int y) {
        if(!ready || routes || !attached || !clip.Visible || frame==null ||
           (code<0x200 && !clip.Focused))return;
        if(clock.ElapsedMilliseconds-lastFrame>1100){ReleaseLocal();return;}
        int px=x<0?-1:x*frame.Width/clip.Width,py=y<0?-1:y*frame.Height/clip.Height;
        Command(new {op="input",generation=generation,@event=code,token=token,key=key,x=px,y=py});
    }
    void BindPanel() {
        clip.Paint+=(s,e)=>{
            if(frame!=null && clock.ElapsedMilliseconds-lastFrame<2500)
                e.Graphics.DrawImage(frame,clip.ClientRectangle);
            else TextRenderer.DrawText(e.Graphics,"Waiting for a fresh sandbox view",Font,clip.ClientRectangle,Color.White);
        };
        clip.MouseDown+=(s,e)=>{
            // This event is delivered only to our visible game control. Its
            // top-level owner can differ during the first activation click.
            if(!ready || routes || !clip.Visible)return;
            if(!clip.Focused && ContainsFocus)clip.Focus();
            if(e.Button==MouseButtons.Left || e.Button==MouseButtons.Right)
                Relay(e.Button==MouseButtons.Left?0x201:0x204,0,e.X,e.Y);
        };
        clip.MouseUp+=(s,e)=>{
            if(e.Button==MouseButtons.Left || e.Button==MouseButtons.Right)
                Relay(e.Button==MouseButtons.Left?0x202:0x205,0,e.X,e.Y);
        };
        clip.MouseMove+=(s,e)=>{if(e.Button!=MouseButtons.None)Relay(0x200,0,e.X,e.Y);};
        clip.MouseWheel+=(s,e)=>Relay(0x20a,e.Delta,e.X,e.Y);
        clip.KeyDown+=(s,e)=>{
            if(e.KeyCode==Keys.F8){StopLocal();e.SuppressKeyPress=true;return;}
            if(e.KeyData==Keys.F10){ToggleMenu();e.SuppressKeyPress=true;return;}
            if(e.Alt || e.Control || e.KeyCode==Keys.LWin || e.KeyCode==Keys.RWin)return;
            if(e.KeyCode==Keys.Space || e.KeyCode==Keys.Enter || e.KeyCode==Keys.Tab || e.KeyCode==Keys.Back || e.KeyCode==Keys.Escape || (e.KeyValue>=33 && e.KeyValue<=46) || (e.KeyValue>=112 && e.KeyValue<=123)){
                Relay(0x100,e.KeyValue,0,0);e.Handled=true;
            }
        };
        clip.KeyPress+=(s,e)=>{if(!Char.IsControl(e.KeyChar) && e.KeyChar!=' ')Relay(0x102,e.KeyChar,0,0);e.Handled=true;};
        clip.KeyUp+=(s,e)=>{if(e.KeyCode!=Keys.F8 && e.KeyCode!=Keys.F10)Relay(0x101,e.KeyValue,0,0);};
        clip.LostFocus+=(s,e)=>ReleaseLocal();
        Deactivate+=(s,e)=>ReleaseLocal();
    }
    void StopLocal() {
        ReleaseLocal();
        Command(new {op="stop",generation=generation});
    }
    void ToggleMenu() {
        if(!ready || closing || web==null || !ContainsFocus)return;
        web.Focus();
        web.CoreWebView2.PostWebMessageAsJson("{\"kind\":\"gameMenu\"}");
    }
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
        BindPanel();
        if(test){ShowInTaskbar=false;}
        clip.BackColor=BackColor;
        clip.Visible=false;
        Controls.Add(clip);
        timer.Tick+=(s,e)=>{try{UpdateFrame();}catch(Exception){Fail("view-error");}};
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
        routes=false;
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
            clip.Visible=false;
            DisposeView();
            if(test){
                TraceEvent("manual-control");
                Console.Error.WriteLine("TabZ: "+reason);
                Environment.ExitCode=1;Close();return;
            }
            Text=title+"  |  Training stopped";
            var retry=new Button {Text="Training stopped. Retry dashboard",AutoSize=true,
                BackColor=Color.FromArgb(31,56,76),ForeColor=Color.White,Padding=new Padding(14)};
            Controls.Add(retry);
            retry.Location=new Point((ClientSize.Width-retry.Width)/2,(ClientSize.Height-retry.Height)/2);
            retry.Click+=(s,e)=>{
                if(closing || !failed)return;
                Controls.Remove(retry);retry.Dispose();Text=title;
                failed=recoveryQueued=false;autoAvailable=true;
                if(controller!=null && controller.HasExited){controller.Dispose();controller=null;}
                BeginView(true,false);
            };
        });
    }
    void Backend() {
        var python=Environment.GetEnvironmentVariable("TABZ_PYTHON");
        if(String.IsNullOrEmpty(python)) python="python.exe";
        if(pixels!=null)pixels.Dispose();
        if(mapping!=null)mapping.Dispose();
        channel="TabZView_"+Guid.NewGuid().ToString("N");
        mapping=MemoryMappedFile.CreateNew("Local\\"+channel,32+1920*1200*4);
        pixels=mapping.CreateViewAccessor(0,0,MemoryMappedFileAccess.Read);
        attached=game=menu=busy=false;sequence=token=newsToken=0;
        string args="-B -s -u ui/isolation.py dashboard "+channel+(test && fault=="launcher"?" --launcher-test":test?" --fixture \""+Application.ExecutablePath+"\"":"");
        var p=new ProcessStartInfo(python,args){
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
                    if((string)row["kind"]=="dock"){
                        attached=(bool)row["attached"];game=(bool)row["game"];menu=(bool)row["menu"];
                        busy=(bool)row["busy"];problem=(string)row["issue"];
                        newsToken=Convert.ToInt32(row["newsToken"]);
                        if(!attached){clip.Visible=false;if(frame!=null){frame.Dispose();frame=null;}}
                        SendDock();return;
                    }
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
        if(keyData==Keys.F10 && ready){
            ToggleMenu();return true;
        }
        if(keyData==Keys.F2 && ready && !attached && !busy && !routes){
            RequestOpen();return true;
        }
        if(keyData==Keys.F8 && controller!=null) {
            StopLocal();
            return true;
        }
        return base.ProcessCmdKey(ref msg,keyData);
    }
    void RequestOpen() {
        if(!ready || attached || busy || routes)return;
        busy=true;problem="";SendDock();
        Command(new {op="open",generation=generation});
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
            if(op=="routes"){routes=(bool)msg["open"];if(routes)ReleaseLocal();Place();return;}
            if(op=="open"){RequestOpen();return;}
            if(op=="closeNews"){
                if(!routes && clip.Visible && newsToken!=0 && newsToken==token &&
                   Convert.ToInt32(msg["token"])==token)
                    Command(new {op=op,generation=generation,token=token});
                return;
            }
            if(op=="menu" || op=="restart" || op=="signout" || op=="realign" || op=="reconnect"){
                ReleaseLocal();
                Command(new {op=op,generation=generation});return;
            }
            if(op=="start" && (test || !Attached || !game || routes || menu))return;
            if(op=="start")autoAvailable=true;
            if(op=="start" || op=="pause" || op=="stop" || op=="locks" || op=="settings")
                controller.StandardInput.WriteLine(System.Text.RegularExpressions.Regex.Replace(text,@"[^\u0000-\u007F]",
                    m=>"\\u"+((int)m.Value[0]).ToString("x4")));
        } catch(Exception ex){Fail("message-"+ex.GetType().Name,ex.HResult);}
    }
    void SendDock() {
        if(!ready || closing)return;
        var value=json.Serialize(new {kind="dock",version=version,attached=Attached,game=game,menu=menu,busy=busy,issue=problem,newsToken=newsToken});
        try {web.CoreWebView2.PostWebMessageAsJson(value);}
        catch(Exception){Loss(CoreWebView2ProcessFailedKind.BrowserProcessExited,generation,null);}
    }
    [DllImport("user32.dll")] static extern IntPtr ChildWindowFromPointEx(IntPtr parent,Point pt,uint flags);
    [DllImport("user32.dll")] static extern int MapWindowPoints(IntPtr from,IntPtr to,ref Point pt,uint count);
    [DllImport("user32.dll")] static extern bool PostMessageW(IntPtr hwnd,uint code,IntPtr w,IntPtr l);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd,out uint pid);
    bool TestPoint(Control surface,Point p) {
        if(!test || !Isolated() || !surface.ClientRectangle.Contains(p))return false;
        var target=Handle;
        MapWindowPoints(surface.Handle,Handle,ref p,1);
        for(int i=0;i<24;i++){
            var child=ChildWindowFromPointEx(target,p,3);
            if(child==Zero || child==target)break;
            MapWindowPoints(target,child,ref p,1);
            target=child;
        }
        uint pid;
        uint thread=GetWindowThreadProcessId(target,out pid);
        if(thread==0 || DeskName(GetThreadDesktop(thread))!=Environment.GetEnvironmentVariable("TABZ_SANDBOX"))return false;
        if(surface==clip && target!=clip.Handle)return false;
        var l=new IntPtr((p.Y<<16)|(p.X&65535));
        return PostMessageW(target,0x200,Zero,l) && PostMessageW(target,0x201,new IntPtr(1),l) && PostMessageW(target,0x202,Zero,l);
    }
    bool TestMirror(int x,int y) {
        return TestPoint(clip,new Point((x*clip.Width+frame.Width/2)/frame.Width,(y*clip.Height+frame.Height/2)/frame.Height));
    }
    async System.Threading.Tasks.Task<bool> TestButton(string id,bool click) {
        if(!test || !Isolated())return false;
        string locate="(()=>{const b=document.getElementById("+json.Serialize(id)+");"+
            "if(!b||b.disabled)return [];const r=b.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2;"+
            "if(!r.width||!r.height||!b.contains(document.elementFromPoint(x,y)))return [];"+
            "return [Math.round(x*devicePixelRatio),Math.round(y*devicePixelRatio)]})()";
        for(int i=0;i<30;i++){
            var xy=json.Deserialize<int[]>(await web.CoreWebView2.ExecuteScriptAsync(locate));
            if(xy!=null && xy.Length==2){
                var point=new Point(xy[0],xy[1]);
                if(!clip.Visible || !clip.Bounds.Contains(point))return !click || TestPoint(web,point);
            }
            await System.Threading.Tasks.Task.Delay(40);
        }
        return false;
    }
    async System.Threading.Tasks.Task<bool> TestGameMenu(bool launcher) {
        if(!await TestButton("menu",true)){Fail("menu-hit");return false;}
        foreach(string action in new[]{"launcher","realign","reconnect","restart","signout"})
            if(!await TestButton(action,false)){Fail("menu-hidden-"+action);return false;}
        if(attached){
            if(!await TestButton("restart",true) || !await TestButton("cancelAction",true) ||
               !await TestButton("realign",false)){Fail("menu-confirmation");return false;}
        }
        if(!await TestButton(launcher?"realign":"menu",true)){Fail("menu-action");return false;}
        string closed="document.getElementById('gameActions').hidden";
        if(launcher)closed+=" && !!document.getElementById('notice').textContent";
        for(int i=0;i<50;i++){
            if(await web.CoreWebView2.ExecuteScriptAsync(closed)=="true"){
                Stage(launcher?"menu-launcher":attached?"menu-game":"menu-welcome");
                return true;
            }
            await System.Threading.Tasks.Task.Delay(40);
        }
        Fail("menu-dismiss");return false;
    }
    async System.Threading.Tasks.Task<bool> TestLocks() {
        bool compact=await web.CoreWebView2.ExecuteScriptAsync("compact.matches")=="true";
        if(compact && !await TestButton("compact",true))return false;
        bool mouse=false,keys=false;
        foreach(string id in new[]{"mouse","keys","mouse","keys"}){
            if(!await TestButton(id,true))return false;
            if(id=="mouse")mouse=!mouse;else keys=!keys;
            string check="state.mouse==="+(mouse?"true":"false")+" && state.keys==="+(keys?"true":"false")+
                         " && state.mouse===on('mouse') && state.keys===on('keys')";
            for(int i=0;;i++){
                if(await web.CoreWebView2.ExecuteScriptAsync(check)=="true")break;
                if(i>=30)return false;
                await System.Threading.Tasks.Task.Delay(40);
            }
        }
        if(compact && !await TestButton("compact",true))return false;
        return await WaitFrame(960,608);
    }
    async System.Threading.Tasks.Task<bool> TestRestart() {
        if(!test || fault!="launcher" || !Isolated())return false;
        var oldFrame=frame;
        int oldToken=token;
        if(!await TestButton("menu",true) || !await TestButton("restart",true) ||
           !await TestButton("confirmAction",true))return false;
        // Require a new capture after the old launcher detaches. An unchanged
        // view of the old sign-in screen must not count as a successful restart.
        for(int i=0;i<120 && (oldFrame==frame || frame==null || oldToken==token);i++)
            await System.Threading.Tasks.Task.Delay(60);
        if(oldFrame==frame || oldToken==token || !await WaitFrame(1024,701))return false;
        if(!await TestButton("dismiss",true))return false;
        await System.Threading.Tasks.Task.Delay(350);
        return true;
    }
    async System.Threading.Tasks.Task<bool> WaitFrame(int w,int h) {
        for(int i=0;i<100;i++) {
            if(clip.Visible && frame!=null && frame.Width==w && frame.Height==h && clock.ElapsedMilliseconds-lastFrame<500)return true;
            await System.Threading.Tasks.Task.Delay(60);
        }
        return false;
    }
    async System.Threading.Tasks.Task<bool> TestLauncher() {
        if(!test || !Isolated() || !await WaitFrame(1024,701)){Fail("launcher-render");return false;}
        await System.Threading.Tasks.Task.Delay(350);
        Stage("launcher-rendered");
        if(!await TestGameMenu(true))return false;
        if(!await TestRestart()){Fail("launcher-restart");return false;}
        Stage("launcher-restarted");
        foreach(int y in new[]{276,336}) {
            if(!TestMirror(310,y)){Fail("edit-hit");return false;}
            await System.Threading.Tasks.Task.Delay(160);
            if(!clip.Focused){Fail("edit-focus");return false;}
            if(frame.Width!=1024 || frame.Height!=701){Fail("edit-overlay");return false;}
            var box=new Rectangle(295,y-10,80,20);
            using(var before=frame.Clone(box,PixelFormat.Format32bppRgb)){
                foreach(char ch in "demo")PostMessageW(clip.Handle,0x102,new IntPtr((int)ch),new IntPtr(1));
                await System.Threading.Tasks.Task.Delay(480);
                if(frame.Width!=1024 || frame.Height!=701){Fail("typing-overlay");return false;}
                int changed=0;
                for(int j=0;j<box.Height;j++)for(int i=0;i<box.Width;i++)
                    if(before.GetPixel(i,j)!=frame.GetPixel(i+box.X,j+box.Y))changed++;
                if(changed<30){Fail("edit-unchanged-"+y);return false;}
            }
        }
        Stage("edits-verified");
        if(!TestMirror(66,58) || !await WaitFrame(460,318)){Fail("training-options");return false;}
        Stage("options-opened");
        if(!TestMirror(230,287) || !await WaitFrame(1024,701)){Fail("cancel-options");return false;}
        Stage("options-closed");
        return true;
    }
    async void Verify() {
        try {
            for(int i=0;i<40 && (slot.Width<960 || slot.Height<608);i++)
                await System.Threading.Tasks.Task.Delay(50);
            if(slot.Width<960 || slot.Height<608){Fail("fixture-layout");return;}
            if(!await TestGameMenu(false))return;
            if(!await TestButton("open",true)){Fail("open-hit");return;}
            for(int i=0;i<45 && !busy && !attached;i++)await System.Threading.Tasks.Task.Delay(50);
            if(!busy && !attached){
                Fail("open-click");return;
            }
            Stage("open-clicked");
            if(fault=="launcher"){
                if(!await TestLauncher())return;
                Stage("input-verified");
                Stage("verified");Environment.ExitCode=0;Close();return;
            }
            // Replay the title → character → map transition with a separate
            // hub window present. These buttons belong to the test fixture.
            if(!await WaitFrame(1024,701) || !TestMirror(118,32)){Fail("title-hit");return;}
            for(int i=0;i<70 && (frame==null || frame.Width!=1024 ||
                    frame.GetPixel(78,32).ToArgb()!=Color.SkyBlue.ToArgb());i++)
                await System.Threading.Tasks.Task.Delay(45);
            if(frame==null || frame.Width!=1024 || frame.GetPixel(78,32).ToArgb()!=Color.SkyBlue.ToArgb() ||
                !TestMirror(118,32)){Fail("slot-hit");return;}
            Stage("picker-verified");
            bool rendered=false;
            for(int i=0;i<110;i++){
                if(frame!=null && game && frame.Width==960 && frame.Height==608 && clip.Visible &&
                    frame.GetPixel(30,30).ToArgb()==Color.SeaGreen.ToArgb()){rendered=true;break;}
                await System.Threading.Tasks.Task.Delay(60);
            }
            if(!rendered){Fail("fixture-render");return;}
            Stage("fixture");
            if(!await TestGameMenu(false))return;
            if(!await TestLocks()){Fail("input-locks");return;}
            Stage("locks-verified");
            await System.Threading.Tasks.Task.Delay(120);
            if(!TestPoint(clip,new Point(30,30))){Fail("panel-hit");return;}
            for(int i=0;i<45 && frame.GetPixel(30,30).ToArgb()!=Color.SteelBlue.ToArgb();i++)
                await System.Threading.Tasks.Task.Delay(60);
            if(frame.GetPixel(30,30).ToArgb()!=Color.SteelBlue.ToArgb()){Fail("fixture-click");return;}
            Stage("input-verified");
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
            if(!routes || clip.Visible)throw new Exception("Route page occluded");
            await web.CoreWebView2.ExecuteScriptAsync("document.getElementById('play').click()");
            await System.Threading.Tasks.Task.Delay(200);
            if(routes || !clip.Visible)throw new Exception("Game view unavailable");
            Stage("verified");Environment.ExitCode=0;Close();
        } catch(Exception ex){Fail("fixture-"+ex.GetType().Name,ex.HResult);}
    }
    void OnClosing(object sender,FormClosingEventArgs e) {
        if(closing)return;
        closing=true;limit.Stop();Suspend();
        if(controller!=null)try{controller.StandardInput.Close();}catch{}
        DisposeView();
        if(frame!=null)frame.Dispose();
        if(pixels!=null)pixels.Dispose();
        if(mapping!=null)mapping.Dispose();
        TraceEvent("closed","",Environment.ExitCode);
    }
    [DllImport("user32.dll")] static extern IntPtr GetThreadDesktop(uint id);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] static extern IntPtr OpenInputDesktop(int flags,bool inherit,int access);
    [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr desk);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool GetUserObjectInformationW(IntPtr desk,int index,StringBuilder name,int size,out int needed);
    static string DeskName(IntPtr h) {
        int len;var name=new StringBuilder(256);
        return h!=Zero && GetUserObjectInformationW(h,2,name,512,out len)?name.ToString():"";
    }
    static bool Isolated(){
        string expected=Environment.GetEnvironmentVariable("TABZ_SANDBOX");
        if(String.IsNullOrEmpty(expected) || !expected.StartsWith("TabZ_") || DeskName(GetThreadDesktop(GetCurrentThreadId()))!=expected)return false;
        var h=OpenInputDesktop(0,false,1);
        try {string active=DeskName(h);return active.Length>0 && active!=expected;}
        finally {if(h!=Zero)CloseDesktop(h);}
    }
    [STAThread]
    static void Main(string[] args) {
        bool test=args.Contains("--self-test"),first;
        if((test || args.Contains("--fixture")) && !Isolated()){Environment.ExitCode=2;return;}
        if(test && (!args.Contains("--contained") || Console.ReadLine()!="GO")){Environment.ExitCode=2;return;}
        SetProcessDPIAware();
        if(args.Contains("--fixture")){
            using(var fixture=new TestWindow {Text="PokemonZ Tabs",ShowInTaskbar=false,Size=new Size(1040,740)}){
                var panel=new Panel {Text="Pokemon Z",BackColor=Color.SeaGreen,Size=new Size(960,608),Location=new Point(26,68)};
                panel.MouseUp+=(s,e)=>{panel.BackColor=Color.SteelBlue;};
                fixture.Controls.Add(panel);
                var choose=new Button {Text="Click To Start",FlatStyle=FlatStyle.Flat,UseVisualStyleBackColor=false,
                    BackColor=Color.White,Location=new Point(62,14),Size=new Size(150,36)};
                choose.Click+=(s,e)=>{
                    if(choose.Text=="Click To Start"){choose.Text="Slot 1";choose.BackColor=Color.SkyBlue;}
                    else choose.Visible=false;
                };
                fixture.Controls.Add(choose);
                // A separate BYOND hub can remain open above the embedded game.
                var hub=new Form {Text="BYOND",ShowInTaskbar=false,ClientSize=new Size(922,482)};
                fixture.Shown+=(s,e)=>hub.Show();
                fixture.FormClosed+=(s,e)=>hub.Dispose();
                var limit=new Timer {Interval=30000};
                limit.Tick+=(s,e)=>fixture.Close();limit.Start();
                Application.Run(fixture);
            }
            return;
        }
        using(var mutex=new System.Threading.Mutex(true,"Local\\TabZ-Browser"+(test?Guid.NewGuid().ToString():""),out first)){
            if(!first)return;
            Application.EnableVisualStyles();
            Application.Run(new TabZ(test));
        }
    }
}
