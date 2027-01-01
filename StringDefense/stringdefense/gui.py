"""The StringDefense window."""
import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from . import install

CHARACTERS = [
    "Alisa", "Anna", "Armor King", "Asuka", "Azucena", "Bob", "Bryan", "Claudio", "Clive",
    "Devil Jin", "Dragunov", "Eddy", "Fahkumram", "Feng", "Heihachi", "Hwoarang", "Jack-8", "Jin",
    "Jun", "Kazuya", "King", "Kuma", "Kunimitsu", "Lars", "Law", "Lee", "Leo", "Leroy", "Lidia",
    "Lili", "Miary Zo", "Nina", "Panda", "Paul", "Raven", "Reina", "Roger Jr", "Shaheen", "Steve",
    "Victor", "Xiaoyu", "Yoshimitsu", "Zafina",
]


class Window:
    """`generate(character, out, count, refresh, log)` does the work."""

    def __init__(self, root, home, generate):
        self.root, self.generate = root, generate
        self.settings_path = Path(home) / "settings.json"
        self.messages = queue.Queue()
        settings = self.load_settings()
        game = install.game_folder(settings.get("game", "")) or install.find_game()

        self.character = tk.StringVar(value=settings.get("character", "Law"))
        self.game = tk.StringVar(value=str(game or ""))
        self.count = tk.StringVar(value=str(settings.get("count", 8)))
        self.refresh = tk.BooleanVar(value=False)

        root.title("StringDefense")
        root.minsize(620, 420)
        frame = ttk.Frame(root, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(5, weight=1)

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

        box = ttk.Frame(frame)
        box.grid(row=5, column=0, columnspan=3, sticky="nsew", pady=(10, 0))
        scroll = ttk.Scrollbar(box)
        scroll.pack(side="right", fill="y")
        self.output = tk.Text(box, height=14, wrap="word", state="disabled",
                              yscrollcommand=scroll.set)
        self.output.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.output.yview)

        self.game.trace_add("write", lambda *_: self.check_folder())
        self.check_folder()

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
        self.button.config(state="normal" if game else "disabled")
        return game

    def write(self, line):
        self.output.config(state="normal")
        self.output.insert("end", line + "\n")
        self.output.see("end")
        self.output.config(state="disabled")

    def start(self):
        game = self.check_folder()
        if not game:
            return
        self.output.config(state="normal")
        self.output.delete("1.0", "end")
        self.output.config(state="disabled")
        count = self.count.get().strip()
        if not count.isdigit() or int(count) < 1:
            self.write("Strings must be a number, 1 or more.")
            return
        self.save_settings(game, int(count))
        self.button.config(state="disabled")
        job = (self.character.get(), install.drills_folder(game), int(count), self.refresh.get())
        threading.Thread(target=self.work, args=job, daemon=True).start()
        self.root.after(50, self.poll)

    def work(self, *job):
        """Runs off the window's thread, so it only talks through the queue."""
        try:
            self.generate(*job, self.messages.put)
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
                self.check_folder()
                return
            self.write(line)


def run(home, generate):
    root = tk.Tk()
    Window(root, home, generate)
    root.mainloop()
    return 0
