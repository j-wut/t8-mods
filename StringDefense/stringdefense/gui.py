"""The StringDefense window."""
import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from . import autoload, install, library

CHARACTERS = [
    "Alisa", "Anna", "Armor King", "Asuka", "Azucena", "Bob", "Bryan", "Claudio", "Clive",
    "Devil Jin", "Dragunov", "Eddy", "Fahkumram", "Feng", "Heihachi", "Hwoarang", "Jack-8", "Jin",
    "Jun", "Kazuya", "King", "Kuma", "Kunimitsu", "Lars", "Law", "Lee", "Leo", "Leroy", "Lidia",
    "Lili", "Miary Zo", "Nina", "Panda", "Paul", "Raven", "Reina", "Roger Jr", "Shaheen", "Steve",
    "Victor", "Xiaoyu", "Yoshimitsu", "Zafina",
]


class Window:
    """`generate(character, out, count, refresh, log)` does the work.

    `solve(drill)` gives a drill's solutions or None if it needs the data that
    `get_data(character, log)` downloads.
    """

    def __init__(self, root, home, generate, solve=lambda drill: None, get_data=None):
        self.root, self.generate = root, generate
        self.solve, self.get_data = solve, get_data
        self.settings_path = Path(home) / "settings.json"
        self.messages = queue.Queue()
        settings = self.load_settings()
        game = install.game_folder(settings.get("game", "")) or install.find_game()

        self.character = tk.StringVar(value=settings.get("character", "Law"))
        self.game = tk.StringVar(value=str(game or ""))
        self.count = tk.StringVar(value=str(settings.get("count", 8)))
        self.refresh = tk.BooleanVar(value=False)

        root.title("StringDefense")
        root.geometry("1240x740")
        root.minsize(760, 600)
        frame = ttk.Frame(root, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(6, weight=1)
        frame.rowconfigure(8, weight=1)

        ttk.Label(frame, text="TEKKEN 8 folder").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.game).grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(frame, text="Browse...", command=self.browse).grid(row=0, column=2)
        self.status = ttk.Label(frame)
        self.status.grid(row=1, column=1, columnspan=2, sticky="w", padx=8)

        ttk.Label(frame, text="Character").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Combobox(frame, textvariable=self.character, values=CHARACTERS, state="readonly",
                     height=20).grid(row=2, column=1, sticky="w", padx=8)
        ttk.Label(frame, text="Strings").grid(row=3, column=0, sticky="w", pady=4)
        row = ttk.Frame(frame)
        row.grid(row=3, column=1, sticky="w", padx=8)
        ttk.Spinbox(row, textvariable=self.count, from_=1, to=200, width=6).pack(side="left")
        ttk.Label(row, text="drawn at random by usage, 8 per drill with a reactable low").pack(side="left", padx=8)
        ttk.Checkbutton(frame, text="Download fresh data from djab.gg",
                        variable=self.refresh).grid(row=4, column=1, sticky="w", padx=8, pady=4)
        self.button = ttk.Button(frame, text="Generate", command=self.start)
        self.button.grid(row=4, column=2)

        bar = ttk.Frame(frame)
        bar.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(12, 4))
        ttk.Label(bar, text="Saved drills").pack(side="left")
        self.use = ttk.Button(bar, text="Make active", command=self.make_active)
        self.use.pack(side="right")
        ttk.Button(bar, text="Reload list", command=self.show_drills).pack(side="right", padx=8)
        self.drills = self.table(frame, 6, 7, [
            ("active", "Active", 60), ("name", "Drill", 430), ("character", "Character", 110),
            ("strings", "Strings", 70), ("saved", "Saved", 140)])
        self.drills.bind("<<TreeviewSelect>>", lambda _: self.show_solutions())
        self.drills.bind("<Double-1>", self.double_click)
        bar = ttk.Frame(frame)
        bar.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(10, 4))
        self.solutions_title = ttk.Label(bar, text="Solutions")
        self.solutions_title.pack(side="left")
        self.fetch = ttk.Button(bar, command=self.fetch_data)
        self.solutions = self.table(frame, 8, 8, [
            ("number", "#", 50), ("string", "String", 130), ("usage", "Usage", 90), ("answer", "Solution", 430),
            ("others", "Also works", 260), ("note", "Note", 260)])

        box = ttk.Frame(frame)
        box.grid(row=9, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        scroll = ttk.Scrollbar(box)
        scroll.pack(side="right", fill="y")
        self.output = tk.Text(box, height=5, wrap="word", state="disabled",
                              yscrollcommand=scroll.set)
        self.output.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.output.yview)

        self.saved = {}         # table row -> library.Saved
        self.shown = None       # the folder the table lists
        self.busy = False
        self.game.trace_add("write", lambda *_: self.check_folder())
        self.check_folder()

    def table(self, frame, row, height, columns):
        box = ttk.Frame(frame)
        box.grid(row=row, column=0, columnspan=3, sticky="nsew")
        tree = ttk.Treeview(box, columns=[c[0] for c in columns], show="headings",
                            height=height, selectmode="browse")
        for key, title, width in columns:
            tree.heading(key, text=title, anchor="w")
            tree.column(key, width=width, minwidth=50, anchor="w",
                        stretch=key == columns[-1][0])
        down = ttk.Scrollbar(box, command=tree.yview)
        across = ttk.Scrollbar(box, orient="horizontal", command=tree.xview)
        tree.config(yscrollcommand=down.set, xscrollcommand=across.set)
        across.pack(side="bottom", fill="x")
        down.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return tree

    def show_drills(self, select=None):
        """Lists the saved drills and selects a file, or the same one as before."""
        before = self.selected()
        select = select or (before.path if before else None)
        game = install.game_folder(self.game.get())
        self.shown = install.drills_folder(game) if game else None
        self.drills.delete(*self.drills.get_children())
        self.saved = {}
        for saved in library.saved_drills(self.shown) if game else []:
            drill = saved.drill
            who = drill.character.replace("_", " ").title()
            name = f"Current {who} drill, saved by OpenDojo" if saved.is_active_file else drill.name
            row = self.drills.insert("", "end", values=(
                "Yes" if saved.active else "", name or saved.path.name, who,
                len(drill.recordings), f"{saved.when:%Y-%m-%d %H:%M}"))
            self.saved[row] = saved
        rows = [r for r, s in self.saved.items() if s.path == select] or list(self.saved)[:1]
        if rows:
            self.drills.selection_set(rows[0])
            self.drills.see(rows[0])
        self.show_solutions()

    def selected(self):
        rows = self.drills.selection()
        return self.saved.get(rows[0]) if rows else None

    def show_solutions(self):
        saved = self.selected()
        self.solutions.delete(*self.solutions.get_children())
        self.solutions_title.config(
            text=f"Solutions: {self.drills.item(self.drills.selection()[0], 'values')[1]}"
            if saved else "Solutions")
        solved = self.solve(saved.drill) if saved else []
        self.fetch.pack_forget()
        if solved is None:
            solved = library.solutions(saved.drill)
            if self.get_data and saved.drill.character != "unknown":
                who = saved.drill.character.replace("_", " ").title()
                self.fetch.config(text=f"Download {who}'s data and solve",
                                  state="disabled" if self.busy else "normal")
                self.fetch.pack(side="right")
        for s in solved:
            self.solutions.insert("", "end", values=(
                s.number, s.string, s.usage, s.answer, " or ".join(s.others), s.note))
        self.update_use_button()

    def update_use_button(self):
        saved = self.selected()
        ready = saved and not saved.active and not self.busy
        self.use.config(state="normal" if ready else "disabled")

    def double_click(self, event):
        if self.drills.identify_row(event.y) and str(self.use["state"]) == "normal":
            self.make_active()

    def make_active(self):
        saved = self.selected()
        if not saved:
            return
        self.clear()
        try:
            autoload.activate(saved.path, self.write)
        except (OSError, ValueError) as err:
            self.write(f"Couldn't make it active: {err}")
        self.show_drills(saved.path)

    def load_settings(self):
        try:
            settings = json.loads(self.settings_path.read_text(encoding="utf-8"))
            return settings if isinstance(settings, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_settings(self, game, count):
        try:
            self.settings_path.write_text(json.dumps(
                {"game": str(game), "character": self.character.get(), "count": count}, indent=2),
                encoding="utf-8")
        except OSError as err:
            self.write(f"Couldn't save your settings: {err}")

    def browse(self):
        chosen = filedialog.askdirectory(title="Choose your TEKKEN 8 folder",
                                         initialdir=self.game.get() or None)
        if chosen:
            self.game.set(str(install.game_folder(chosen) or Path(chosen)))

    def check_folder(self):
        """Says where drills will go, and returns the game folder if it is valid."""
        game = install.game_folder(self.game.get())
        if not game:
            text = "Choose the folder TEKKEN 8 is installed in."
        elif not install.has_opendojo(game):
            text = "OpenDojo (dinput8.dll) isn't installed here. Drills can still be saved."
        else:
            text = "Drills go to Polaris\\Binaries\\Win64\\opendojo."
        self.status.config(text=text)
        self.button.config(state="normal" if game and not self.busy else "disabled")
        if self.shown != (install.drills_folder(game) if game else None):
            self.show_drills()
        return game

    def clear(self):
        self.output.config(state="normal")
        self.output.delete("1.0", "end")
        self.output.config(state="disabled")

    def write(self, line):
        self.output.config(state="normal")
        self.output.insert("end", line + "\n")
        self.output.see("end")
        self.output.config(state="disabled")

    def start(self):
        game = self.check_folder()
        if not game:
            return
        self.clear()
        count = self.count.get().strip()
        if not count.isdigit() or int(count) < 1:
            self.write("Strings must be a number, 1 or more.")
            return
        self.save_settings(game, int(count))
        self.before = {s.path for s in library.saved_drills(install.drills_folder(game))}
        self.run(self.generate, self.character.get(), install.drills_folder(game), int(count),
                 self.refresh.get())

    def fetch_data(self):
        """Gets the selected drill's character, once: it is cached after that."""
        saved = self.selected()
        if not saved or self.busy:
            return
        self.clear()
        self.before = set(self.saved[row].path for row in self.saved)
        self.run(self.get_data, saved.drill.character)

    def run(self, task, *job):
        self.busy = True
        self.button.config(state="disabled")
        self.fetch.config(state="disabled")
        self.update_use_button()
        threading.Thread(target=self.work, args=(task, *job), daemon=True).start()
        self.root.after(50, self.poll)

    def work(self, task, *job):
        """Runs off the window's thread, so it only talks through the queue."""
        try:
            task(*job, self.messages.put)
        except Exception as err:    # keep the window usable whatever went wrong
            self.messages.put(f"Something went wrong: {err!r}")
        self.messages.put(None)

    def poll(self):
        while True:
            try:
                line = self.messages.get_nowait()
            except queue.Empty:
                self.root.after(50, self.poll)
                return
            if line is None:
                self.refresh.set(False)
                self.busy = False
                self.check_folder()
                new = sorted((s for s in library.saved_drills(self.shown)
                              if s.path not in self.before and not s.is_active_file),
                             key=lambda s: not s.active)
                self.show_drills(new[0].path if new else None)
                return
            self.write(line)


def run(home, *tasks):
    root = tk.Tk()
    Window(root, home, *tasks)
    root.mainloop()
    return 0
