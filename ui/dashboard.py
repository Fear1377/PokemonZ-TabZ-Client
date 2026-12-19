"""TabZ desktop controller. The dashboard never owns the game process."""
import json
import os
import queue
import subprocess as sp
import threading
import time
import tkinter as tk
from tkinter import ttk
from session import BOT, HIDDEN, INSTALL, PYTHON, ROOT, Session

BG, PANEL, FIELD = "#0f1724", "#192638", "#26374d"
FG, MUTED, MINT, GOLD = "#f2f6fb", "#b2c1d4", "#62e7be", "#ffcb7a"
MODES = {"One wild battle":"single", "Combat assist":"assist", "Train to level":"level",
         "Find a Pokémon":"species", "Quest sequence":"quests", "Karp Kove to level 10":"kove-10",
         "Three Pidgey wins":"pidgey","Pretty Birdy quest":"pretty-birdy"}
AREAS = {"Mellow Meadow":"meadow","Karp Kove":"kove","Bug Bite Forest":"forest",
         "Blue Nest Pass":"pass","Choose by level":"auto"}
SPECIES = {"Magikarp":"magikarp","Feebas":"feebas","Rattata":"wild_rattata","Bidoof":"bidoof"}
ROLES = {"My Pokémon":"player","Partner":"partner","Both":"both"}
QUESTS = ("Little Rattie's Siblings","Harvest Moon Flowers","Snorlax Hungry!","Bug Problem",
          "Buzz Buzz Good Night","Pretty Birdy")
HINTS = {
    "single":"Walk to the selected area and stop after the first battle.",
    "assist":"Play recognized battle turns only. You control travel.",
    "level":"Travel and battle until you reach your chosen level.",
    "species":"Seek the selected species in its known area. Other encounters can interrupt.",
    "quests":"Complete these quests in story order. Checkpoints belong to this game window.",
    "kove-10":"Travel to Karp Kove and train until level 10.",
    "pidgey":"Travel to Blue Nest Pass and win three Pidgey fights.",
    "pretty-birdy":"Finish Pretty Birdy, including the quest hand-in."
}

def arguments(plan,area,level,species,role,first,last):
    mode=MODES[plan]
    if mode=="single":
        return ["--mode","level","--one-fight","--area",AREAS[area]]
    args=["--mode",mode]
    if mode=="level":
        if not level.isdecimal() or not 1<=int(level)<=100:
            raise ValueError("Enter a target level from 1 to 100.")
        args+=["--area",AREAS[area],"--target-level",level]
    if mode=="species":
        args+=["--species",SPECIES[species]]
    if mode=="assist":
        args+=["--assist-roles",ROLES[role]]
    if mode=="quests":
        if QUESTS.index(first)>QUESTS.index(last):
            raise ValueError("The first quest must come before the last one.")
        args+=["--quest-from",str(QUESTS.index(first)),"--quest-to",str(QUESTS.index(last))]
    return args

def describe(row):
    name=row.get("msg") or row.get("event") or ""
    if name=="turn":
        return f"Turn {row.get('n','')}  ·  {len(row.get('foes') or [])} opponents"
    if name=="equipped loadout":
        slots=[s.get("name") for s in row.get("slots",[]) if s.get("name") and not s.get("unavailable")]
        return "Moves   " + "  /  ".join(slots)
    if name=="movement":
        return f"Walking   {row.get('tile')}  →  {row.get('destination')}"
    if name=="world route batch":
        return f"Walked {row.get('direction')}   {row.get('source')}  →  {row.get('tile')}"
    if name=="field target selected":
        return f"{row['area']}   ·   Wild target at {row['point']}"
    if name.startswith("fight ") and "xpGained" in row:
        return name.capitalize() + (f"   ·   {row['xpGained']} XP" if row.get("xpGained") else "")
    if name in ("combat profile","scene","partner health") or not name:
        return ""
    detail=row.get("error") or row.get("move") or row.get("reason") or ""
    return f"{name[0].upper()+name[1:]}  {detail}".strip()[:180]

def label(parent,text,size=10,color=FG,bold=False,**kw):
    return tk.Label(parent,text=text,font=("Segoe UI",size,"bold" if bold else "normal"),
                    bg=parent["bg"],fg=color,anchor="w",justify="left",**kw)

def button(parent,text,command,bg=FIELD,fg=FG):
    return tk.Button(parent,text=text,command=command,relief="flat",borderwidth=0,
                     padx=13,pady=8,bg=bg,fg=fg,activebackground="#94cfe2",activeforeground=BG,
                     disabledforeground="#8294a9",cursor="hand2",font=("Segoe UI",10,"bold"))

class Dashboard(tk.Tk):
    def __init__(self):
        super().__init__()
        version = (ROOT / "VERSION").read_text(encoding="ascii").strip()
        self.title(f"TabZ {version}  •  Game control")
        self.configure(bg=BG)
        self.geometry("1388x868")
        self.minsize(900,640)
        self.run=self.reader=self.frame=None
        self.reconnect_ticket=self.automatic_ticket=self.sent_ticket=None
        self.recorder=None
        self.record=tk.BooleanVar(value=False)
        self.paused=self.closing=False
        self.seen=self.retry=0
        self.inbox=queue.Queue()
        self.vars=[tk.StringVar(value=v) for v in (next(iter(MODES)),next(iter(AREAS)),
                   "30",next(iter(SPECIES)),"Both",QUESTS[0],QUESTS[-1])]
        self.mouse,self.keys=tk.BooleanVar(),tk.BooleanVar()
        self.widgets=[]
        self.layout()
        self.protocol("WM_DELETE_WINDOW",self.shutdown)
        self.bind("<F8>",lambda e:self.stop())
        self.after(1,self.tick)

    def layout(self):
        style=ttk.Style(self)
        style.theme_use("clam")
        style.configure("TCombobox",padding=6,arrowsize=14,background=FIELD,bordercolor=FIELD,
                        foreground=FG,fieldbackground=FIELD,arrowcolor=MINT)
        style.map("TCombobox",fieldbackground=[("readonly",FIELD)],foreground=[("readonly",FG)],
                  selectforeground=[("readonly",FG)],selectbackground=[("readonly",FIELD)])
        self.option_add("*TCombobox*Listbox.font",("Segoe UI",11))
        bar=tk.Frame(self,bg=BG)
        bar.pack(fill="x",padx=22,pady=(15,12))
        label(bar,"TabZ",21,MINT,True).pack(side="left")
        label(bar,"  /  Game control",13,MUTED).pack(side="left")
        button(bar,"Open game",self.launch).pack(side="right")
        self.reconnect_btn=button(bar,"Reconnect",self.request_reconnect)
        self.reconnect_btn.pack(side="right",padx=(8,0))
        self.reconnect_btn.configure(state="disabled")
        button(bar,"Route planner",lambda:os.startfile(INSTALL/"world-routes/index.html")).pack(side="right",padx=8)
        self.record_box=tk.Checkbutton(bar,text="Record run",variable=self.record,bg=BG,fg=FG,
            selectcolor=FIELD,activebackground=BG,activeforeground=MINT,font=("Segoe UI",10))
        self.record_box.pack(side="right",padx=8)
        body=tk.Frame(self,bg=BG)
        body.pack(fill="both",expand=True,padx=22,pady=(0,18))
        left=tk.Frame(body,bg=BG)
        left.pack(side="left",fill="both",expand=True)
        right=tk.Frame(body,bg=BG,width=335)
        right.pack(side="right",fill="y",padx=(16,0))
        right.pack_propagate(False)
        live=tk.Frame(left,bg=PANEL,padx=14,pady=6)
        live.pack(fill="both",expand=True)
        self.location=label(live,"Looking for game…",13,FG,True)
        self.location.pack(fill="x")
        holder=tk.Frame(live,bg=BG,width=960,height=608)
        holder.pack(fill="both",expand=True,pady=5)
        self.holder=holder
        holder.pack_propagate(False)
        self.board=label(holder,"Waiting for the active game pane",11,MUTED,wraplength=420)
        self.board.configure(borderwidth=0,padx=0,pady=0)
        self.board.pack(expand=True)
        self.info=label(live,"",10,MUTED,wraplength=480)
        self.info.pack(fill="x")
        activity=tk.Frame(left,bg=PANEL,padx=14,pady=5)
        activity.pack(fill="x",pady=(7,0))
        head=tk.Frame(activity,bg=PANEL)
        head.pack(fill="x")
        label(head,"Activity",12,FG,True).pack(side="left")
        self.status=label(head,"Manual control",10,MINT,True)
        self.status.pack(side="right")
        self.feed=tk.Text(activity,bg=PANEL,fg=FG,wrap="word",relief="flat",font=("Segoe UI",10),
                          state="disabled",height=2,width=45,spacing3=1)
        self.feed.tag_configure("time",foreground=MUTED)
        self.feed.pack(fill="x",pady=(2,0))
        self.note("Choose a plan. You keep control until you press Start.")
        actions=tk.Frame(right,bg=BG)
        actions.pack(side="bottom",fill="x",pady=(12,0))
        self.start_btn=button(actions,"Start",self.start,MINT,BG)
        self.start_btn.pack(side="left",fill="x",expand=True)
        self.pause_btn=button(actions,"Pause",lambda:self.stop(True))
        self.pause_btn.pack(side="left",padx=6)
        self.stop_btn=button(actions,"Stop   F8",self.stop,"#653044","#ffe2e8")
        self.stop_btn.pack(side="right")
        controls=tk.Frame(right,bg=PANEL,padx=16,pady=12)
        controls.pack(side="bottom",fill="x",pady=(12,0))
        label(controls,"My game input",12,FG,True).pack(fill="x")
        self.toggles=[]
        for name,var in [("Mouse clicks & scroll",self.mouse),("Keyboard",self.keys)]:
            line=tk.Frame(controls,bg=PANEL)
            line.pack(fill="x",pady=(6,0))
            label(line,name).pack(side="left")
            btn=button(line,"Allowed",lambda v=var:self.toggle(v))
            btn.configure(pady=4,width=8)
            btn.pack(side="right")
            self.toggles.append((var,btn))
        label(controls,"Locks apply during automation. F8 stops the trainer and unlocks both.",9,MUTED,
              wraplength=292).pack(fill="x",pady=(8,0))
        self.plan=tk.Frame(right,bg=PANEL,padx=16,pady=12)
        self.plan.pack(fill="both",expand=True)
        label(self.plan,"Training plan",12,FG,True).pack(fill="x",pady=(0,5))
        self.select(self.plan,0,MODES).bind("<<ComboboxSelected>>",self.rebuild)
        self.fields=tk.Frame(self.plan,bg=PANEL)
        self.fields.pack(fill="both",expand=True)
        self.rebuild()

    def select(self,parent,index,choices):
        box=ttk.Combobox(parent,textvariable=self.vars[index],values=list(choices),
                         state="readonly",font=("Segoe UI",10),width=24)
        box.pack(fill="x")
        self.widgets.append(box)
        return box

    def rebuild(self,event=None):
        for child in self.fields.winfo_children():
            child.destroy()
        self.widgets=self.widgets[:1]
        mode=MODES[self.vars[0].get()]
        for title,index,values,enabled in [
                ("Area",1,AREAS,mode in ("level","single")),("Target level",2,None,mode=="level"),
                ("Target",3,SPECIES,mode=="species"),("Play turns for",4,ROLES,mode=="assist"),
                ("First quest",5,QUESTS,mode=="quests"),("Last quest",6,QUESTS,mode=="quests")]:
            if enabled:
                label(self.fields,title,9,MUTED).pack(fill="x",pady=(7,2))
                if values:
                    self.select(self.fields,index,values)
                else:
                    box=ttk.Spinbox(self.fields,textvariable=self.vars[index],from_=1,to=100,font=("Segoe UI",11))
                    box.pack(fill="x")
                    self.widgets.append(box)
        label(self.fields,HINTS[mode],9,MUTED,wraplength=290).pack(fill="x",pady=(9,0))

    def note(self,text):
        if not text or text==getattr(self,"previous",None):
            return
        self.previous=text
        if self.recorder:
            self.recorder.event(text)
        self.feed.configure(state="normal")
        self.feed.insert("end",time.strftime("%H:%M:%S   "),"time")
        self.feed.insert("end",text+"\n")
        if int(self.feed.index("end").split(".")[0])>220:
            self.feed.delete("1.0","21.0")
        self.feed.see("end")
        self.feed.configure(state="disabled")

    def launch(self):
        if self.frame or self.run:
            return self.note("The game is already open.")
        try:
            if any(w for w in [self.location.cget("text")] if "dialog" in w):
                return self.note("Finish the open game dialog first.")
            sp.Popen([INSTALL/"PokemonZTabs.exe"],cwd=INSTALL)
        except OSError as e:
            self.note(str(e))

    def toggle(self,var):
        var.set(not var.get())
        self.apply_locks()

    def apply_locks(self):
        if self.run and self.run.guard:
            self.run.guard.set_locked(self.mouse.get(),self.keys.get())
        for var,btn in self.toggles:
            btn.configure(text="Locked" if var.get() else "Allowed",fg=GOLD if var.get() else MINT)

    def start(self):
        if self.run or not self.frame or self.frame.get("processing"):
            return
        try:
            args=arguments(*(v.get() for v in self.vars))
            if self.record.get():
                try:
                    from record_run import Recording
                    self.recorder=Recording(ROOT)
                    self.recorder.add(self.frame)
                except ImportError:
                    raise RuntimeError("Recording requires OpenCV and NumPy. Turn off Record run to continue.")
            session=Session(self.frame["pair"])
            session.start(args,self.mouse.get(),self.keys.get())
        except Exception as e:
            self.finish_recording()
            self.note(str(e))
            return
        self.run=session
        self.outcome=None
        self.record_box.configure(state="disabled")
        self.paused=False
        self.status.configure(text="Connecting…",fg=GOLD)
        self.note(self.vars[0].get()+" requested.")
        for widget in self.widgets:
            widget.configure(state="disabled")
        self.update_buttons()

    def finish_recording(self):
        self.record_box.configure(state="normal")
        if self.recorder:
            rec,self.recorder=self.recorder,None
            rec.finish()
            self.note("Saved in recordings / "+rec.path.name)

    def stop(self,pause=False):
        self.automatic_ticket=None
        self.paused=pause
        if self.run:
            self.run.stop()
            self.status.configure(text="Stopping…",fg=GOLD)
        elif not pause:
            self.status.configure(text="Manual control",fg=MINT)
        if not pause:
            self.mouse.set(False)
            self.keys.set(False)
            self.apply_locks()
        self.update_buttons()

    def update_buttons(self):
        normal,disabled="normal","disabled"
        self.start_btn.configure(text="Resume" if self.paused else "Start",
            state=normal if self.frame and not self.frame.get("processing") and not self.run else disabled)
        self.pause_btn.configure(state=normal if self.run and not self.run.stopping else disabled)
        self.stop_btn.configure(state=normal if self.run or self.paused or self.automatic_ticket else disabled)
        self.reconnect_btn.configure(state=normal if self.reconnect_ticket and not self.run else disabled)

    def request_reconnect(self):
        ticket=self.reconnect_ticket
        if not ticket or self.run or self.closing or ticket==self.sent_ticket:
            return
        self.reconnect_ticket=self.automatic_ticket=None
        self.sent_ticket=ticket
        self.update_buttons()
        try:
            self.reader.stdin.write((ticket+"\n").encode("ascii"))
            self.reader.stdin.flush()
            self.note("Requesting a reconnect on the disconnected tab.")
        except (OSError,AttributeError,ValueError):
            self.note("Game observer unavailable. Reopen the game tab.")

    def monitor(self):
        self.reader=sp.Popen([PYTHON,"-s","-B","-u",ROOT/"ui/observe.py","--managed"],cwd=ROOT,stdin=sp.PIPE,
                             stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=HIDDEN)
        def read(proc):
            for line in proc.stdout:
                try:
                    data=json.loads(line)
                except ValueError:
                    continue
                self.inbox.put((proc,data))
        threading.Thread(target=read,args=(self.reader,),daemon=True).start()
        self.retry=time.monotonic()+6

    def display(self,data):
        self.seen=time.monotonic()
        valid=data.get("pair") and (data.get("area") or data.get("level"))
        self.frame=data if valid else None
        ticket=data.get("reconnect")
        if self.automatic_ticket != ticket:
            self.automatic_ticket=None
        self.reconnect_ticket=None
        if not valid:
            self.location.configure(text="Waiting for game connection" if data.get("disconnected") else "Waiting for character")
            self.board.configure(image="",text=data.get("error","Choose a character in the game window."))
            remaining=int(data.get("remaining",0)+.999)
            if ticket and not remaining and ticket!=self.sent_ticket:
                self.reconnect_ticket=ticket
            info="Live preview unavailable"
            if data.get("disconnected"):
                if remaining:
                    info=f"Waiting {remaining}s for BYOND to recover."
                elif data.get("recovery") or ticket==self.sent_ticket:
                    info=data.get("recovery") or "Checking the game connection…"
                else:
                    info="Use Reconnect to refresh this tab. Check the character before restarting."
            self.info.configure(text=info)
        else:
            if self.recorder and self.run and tuple(data["pair"])==self.run.pair:
                self.recorder.add(data)
            photo=tk.PhotoImage(data=data["preview"])
            scale=min(self.holder.winfo_width()/960,self.holder.winfo_height()/608)
            if scale<.99:
                photo=photo.zoom(2).subsample(3) if scale>=.665 else photo.subsample(2)
            self.photo=photo
            self.board.configure(image=self.photo,text="")
            self.location.configure(text=data.get("area","In game"))
            items=["Live",f"Level {data.get('level','—')}"]
            if "hp" in data:
                items.append(f"{data['hp']} HP")
            if data.get("dialog"):
                items.append("Dialogue open")
            if data.get("processing"): items.append("Turn processing at 0 · input on hold")
            self.info.configure(text="    •    ".join(items))
        if self.run and not self.run.stopping and (not valid or tuple(data["pair"])!=self.run.pair):
            same=tuple(data.get("pair",()))==self.run.pair
            self.stop()
            if same and ticket and not self.run.takeover.is_set():
                self.automatic_ticket=ticket
            self.note(data.get("error","Game view changed.")+" Control returned to you.")
        if self.automatic_ticket and not self.run:
            seconds=int(data.get("remaining",0)+.999)
            self.info.configure(text=f"One reconnect in {seconds}s. Stop cancels." if seconds else "Requesting reconnect…")
            if self.automatic_ticket==self.reconnect_ticket:
                self.request_reconnect()
        self.update_buttons()

    def tick(self):
        try:
            now=time.monotonic()
            if not self.closing:
                if (not self.reader or self.reader.poll() is not None) and now>=self.retry:
                    self.monitor()
                while not self.inbox.empty():
                    proc,data=self.inbox.get_nowait()
                    if proc is self.reader:
                        self.display(data)
                if self.reader and now>self.retry and now-self.seen>6:
                    self.reader.kill()
                    self.display({"error":"Game view timed out. Reconnecting…"})
            if self.run:
                session=self.run
                code=session.poll()
                for row in session.events():
                    if row.get("msg") in ("fight won","fight lost","fight unresolved"):
                        self.outcome=row["msg"].capitalize()
                    self.note(describe(row))
                if code is not None:
                    stopped=session.stopping is not None
                    session.close()
                    self.run=None
                    for widget in self.widgets:
                        widget.configure(state="normal" if isinstance(widget,ttk.Spinbox) else "readonly")
                    if not self.paused and not self.automatic_ticket:
                        self.stop()
                    status=("Paused" if self.paused else "Manual control") if stopped else (
                            "Finished" if code==0 else f"Stopped  ·  code {code}")
                    if not stopped and not code and MODES[self.vars[0].get()]=="single":
                        status=self.outcome or "No battle confirmed"
                    self.status.configure(text=status,fg=MINT if stopped or code==0 else GOLD)
                    self.note(status+". Both input devices are available.")
                    self.finish_recording()
                    self.update_buttons()
                elif not session.stopping and (session.directory/"host.json").exists():
                    self.status.configure(text="Trainer active",fg=MINT)
            if self.closing and not self.run:
                if self.reader and self.reader.poll() is None:
                    self.reader.terminate()
                self.destroy()
                return
        except Exception as error:
            if self.run:
                self.run.close()
                self.run=None
            self.finish_recording()
            self.note(str(error))
            self.status.configure(text="Needs attention",fg=GOLD)
        self.after(110,self.tick)

    def shutdown(self):
        self.closing=True
        self.stop()

if __name__=="__main__":
    Dashboard().mainloop()
