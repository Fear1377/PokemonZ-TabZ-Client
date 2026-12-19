import tkinter as tk
from tkinter import ttk, messagebox
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
try:
    import tabs_io
except Exception as exc:
    tabs_io = None
    IMPORT_ERROR = str(exc)
else:
    IMPORT_ERROR = ""

SLOTS = ((750, 481), (875, 481), (750, 545), (875, 545))

class SkillSwitcher:
    def __init__(self, root):
        self.root = root
        root.title("Pokemon Z — Switch an equipped skill")
        root.resizable(False, False)
        frame = ttk.Frame(root, padding=14)
        frame.grid()
        ttk.Label(frame, text="Open the Skills panel in game, then refresh the list.",
                  wraplength=370).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        ttk.Label(frame, text="Skill to equip").grid(row=1, column=0, sticky="w")
        self.move = ttk.Combobox(frame, state="readonly", width=28)
        self.move.grid(row=1, column=1, sticky="ew", padx=(10, 0))
        ttk.Label(frame, text="Replace attack slot").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.slot = ttk.Combobox(frame, state="readonly", width=28,
                                 values=("1 — upper left", "2 — upper right", "3 — lower left", "4 — lower right"))
        self.slot.current(0)
        self.slot.grid(row=2, column=1, sticky="ew", padx=(10, 0), pady=(8, 0))
        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(buttons, text="Refresh skills", command=self.refresh).grid(row=0, column=0, padx=(0, 8))
        ttk.Button(buttons, text="Drag into slot", command=self.drag).grid(row=0, column=1)
        self.status = ttk.Label(frame, text="", wraplength=370)
        self.status.grid(row=4, column=0, columnspan=2, sticky="w", pady=(12, 0))
        self.moves = {}
        if IMPORT_ERROR:
            self.status.configure(text="Could not connect to the game helper: " + IMPORT_ERROR)
        else:
            self.refresh()

    def refresh(self):
        if tabs_io is None:
            return
        try:
            labels = tabs_io.call("labels")
        except Exception as exc:
            self.status.configure(text="Start the game helper/automation first, then refresh. " + str(exc))
            return
        found = {}
        for x, y, text in labels:
            name = text.strip()
            if 35 <= x < 260 and 55 <= y < 355 and 1 <= len(name) <= 40:
                if any(ch.isalpha() for ch in name):
                    found.setdefault(name.casefold(), (name, (min(x+24, 230), y+8)))
        self.moves = {name: point for name, point in found.values()}
        names = sorted(self.moves, key=str.casefold)
        self.move["values"] = names
        if names:
            self.move.current(0)
            self.status.configure(text=f"Found {len(names)} visible labels. Choose the skill name and destination slot.")
        else:
            self.status.configure(text="No skill names found in the Skills list. Keep the Skills panel open and try Refresh skills.")

    def drag(self):
        name = self.move.get()
        if not name or name not in self.moves:
            messagebox.showinfo("Choose a skill", "Refresh and select a skill visible in the Skills panel.")
            return
        slot = self.slot.current()
        if slot < 0:
            return
        sx, sy = self.moves[name]
        tx, ty = SLOTS[slot]
        try:
            tabs_io.call("manual_drag", sx, sy, tx, ty)
        except Exception as exc:
            self.status.configure(text="Drag did not complete: " + str(exc))
            return
        self.status.configure(text=f"Dragged {name} to attack slot {slot+1}. Check the game panel to confirm it equipped.")

root = tk.Tk()
SkillSwitcher(root)
root.mainloop()
