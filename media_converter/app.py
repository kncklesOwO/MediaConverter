"""The main window."""
import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from tkinterdnd2 import DND_FILES, TkinterDnD

from . import __version__, engine, store, win

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
ICON = ROOT / "assets" / "icon.ico"
FILE_TYPES = [("Audio and video", " ".join("*" + e for e in sorted(engine.MEDIA_EXTENSIONS))),
              ("All files", "*.*")]
DARK = {"bg": "#2b2b2b", "field": "#383838", "fg": "#e6e6e6", "muted": "#a8a8a8",
        "line": "#555555", "active": "#454545", "select": "#5a5a5a", "bar": "#9a9a9a"}


def human_size(size):
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit in ("bytes", "KB") else f"{size:.1f} {unit}"
        size /= 1024


def human_time(seconds):
    minutes, seconds = divmod(int(seconds + 0.5), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def describe(info):
    known = lambda codec: codec and codec != "unknown"
    parts = []
    if info.duration:
        parts.append(human_time(info.duration))
    if info.size:
        parts.append(human_size(info.size))
    if info.width:
        parts.append(f"{info.width}×{info.height}")
    if known(info.vcodec):
        parts.append(info.vcodec.split(".")[0].upper())
    if known(info.acodec):
        audio = info.acodec.split(".")[0].upper()
        if info.sample_rate:
            audio += f" {info.sample_rate / 1000:g} kHz"
        if info.channels:
            audio += {1: " mono", 2: " stereo"}.get(info.channels, f" {info.channels} channels")
        parts.append(audio)
    return "  |  ".join(parts) or "No details available before downloading."


class App(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()
        self.withdraw()  # until everything is in place, to avoid flicker
        self.title("Media Converter")
        self.iconbitmap(default=str(ICON))
        self.settings = store.load("settings.json", dict)
        self.history = [h for h in store.load("history.json", list) if isinstance(h, dict)]
        self.info = None      # MediaInfo of the current input
        self.task = None      # running conversion
        self.last_output = None
        self.probe_id = 0     # results of outdated probes are ignored
        self.events = queue.SimpleQueue()
        self.workers = 0
        self.history_window = None
        self.notification = None  # (timer, function) that removes the tray icon

        get = self.settings.get
        opt = engine.Options(get("format"), get("bitrate"), get("sample_rate"), get("channels"),
                             get("resolution"), get("quality"), get("codec"))
        self.source = tk.StringVar()
        self.allowed = tk.BooleanVar()
        self.format = tk.StringVar(value=opt.format)
        self.bitrate = tk.StringVar(value=f"{opt.bitrate} kbps")
        self.rate = tk.StringVar(value=self.rate_text(opt.sample_rate))
        self.channels = tk.StringVar(value=opt.channels)
        self.resolution = tk.StringVar(value=opt.resolution)
        self.quality = tk.StringVar(value=opt.quality)
        self.codec = tk.StringVar(value=opt.codec)
        folder = get("folder")
        self.folder = tk.StringVar(
            value=folder if isinstance(folder, str) and folder else str(store.default_output()))
        self.dark = tk.BooleanVar(value=get("dark") is True)

        self.build()
        self.apply_theme()
        self.source.trace_add("write", self.source_changed)
        self.format_changed()
        self.drop_target_register(DND_FILES)
        self.dnd_bind("<<Drop>>", self.dropped)
        self.protocol("WM_DELETE_WINDOW", self.close)
        if not (engine.find_tool("ffmpeg") and engine.find_tool("ffprobe")):
            self.set_status("FFmpeg was not found. Reinstall Media Converter, or add FFmpeg to PATH.",
                            error=True)
        self.resizable(True, False)
        self.fit()
        self.deiconify()
        win.dark_title_bar(self, self.dark.get())
        threading.Thread(target=engine.clean_stale_temp, daemon=True).start()

    # --- layout -------------------------------------------------------------

    def build(self):
        self.columnconfigure(0, weight=1)
        body = ttk.Frame(self, padding=12)
        body.grid(sticky="nsew")
        body.columnconfigure(0, weight=1)

        def group(title, row):
            frame = ttk.LabelFrame(body, text=title, padding=(10, 6, 10, 10))
            frame.grid(row=row, sticky="ew", pady=(0, 10))
            return frame

        box = group("Input file or link", 0)
        box.columnconfigure(0, weight=1)
        self.source_entry = ttk.Entry(box, textvariable=self.source, width=72)
        self.source_entry.grid(row=0, column=0, sticky="ew")
        self.source_entry.bind("<Return>", lambda _: self.load_source())
        self.browse_button = ttk.Button(box, text="Browse…", command=self.browse)
        self.browse_button.grid(row=0, column=1, padx=(8, 0))
        self.name_label = ttk.Label(box, anchor="w", width=60)
        self.name_label.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.detail_label = ttk.Label(box, style="Muted.TLabel", anchor="w", width=60)
        self.detail_label.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(2, 0))
        self.link_row = ttk.Frame(box)
        self.link_row.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.allowed_box = ttk.Checkbutton(
            self.link_row, variable=self.allowed, command=self.refresh,
            text="I own this media or have permission to download it")
        self.allowed_box.pack(side="left")
        self.check_button = ttk.Button(self.link_row, text="Check link", command=self.load_source)
        self.check_button.pack(side="right")

        box = group("Output format", 1)
        self.format_buttons = []
        for row, (title, formats) in enumerate((("Audio", engine.AUDIO_FORMATS),
                                                ("Video", engine.VIDEO_FORMATS))):
            ttk.Label(box, text=title, width=8).grid(row=row, column=0, sticky="w", pady=2)
            for col, fmt in enumerate(formats, 1):
                button = ttk.Radiobutton(box, text=fmt.upper(), value=fmt, width=9,
                                         variable=self.format, command=self.format_changed)
                button.grid(row=row, column=col, sticky="w")
                self.format_buttons.append(button)

        box = self.settings_box = group("Settings", 2)
        self.combos = {}
        for key, title, variable, values in (
                ("bitrate", "Bitrate", self.bitrate, [f"{b} kbps" for b in engine.BITRATES]),
                ("rate", "Sample rate", self.rate, ()),
                ("channels", "Channels", self.channels, tuple(engine.CHANNELS)),
                ("resolution", "Resolution", self.resolution, tuple(engine.RESOLUTIONS)),
                ("quality", "Quality", self.quality, engine.QUALITIES),
                ("codec", "Codec", self.codec, ())):
            label = ttk.Label(box, text=title)
            combo = ttk.Combobox(box, textvariable=variable, values=values, state="readonly",
                                 width=17)
            combo.bind("<<ComboboxSelected>>", self.combo_changed)
            self.combos[key] = (label, combo)
        self.advice_label = ttk.Label(box, style="Muted.TLabel", anchor="w", justify="left",
                                      width=60)
        self.advice_label.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        box.columnconfigure(3, weight=1)

        box = group("Output folder", 3)
        box.columnconfigure(0, weight=1)
        ttk.Entry(box, textvariable=self.folder, state="readonly").grid(row=0, column=0, sticky="ew")
        self.change_button = ttk.Button(box, text="Change…", command=self.choose_folder)
        self.change_button.grid(row=0, column=1, padx=(8, 0))
        ttk.Button(box, text="Open folder", command=self.open_folder).grid(
            row=0, column=2, padx=(8, 0))

        self.bar = ttk.Progressbar(body, maximum=100)
        self.bar.grid(row=4, sticky="ew")
        # Two lines are reserved, so messages never resize the window.
        self.status_label = tk.Label(body, anchor="nw", justify="left", height=2, bd=0)
        self.status_label.grid(row=5, sticky="ew", pady=(6, 8))
        self.status_label.bind("<Configure>", lambda e: self.status_label.configure(
            wraplength=max(200, e.width - 8)))

        row = ttk.Frame(body)
        row.grid(row=6, sticky="ew")
        ttk.Button(row, text="History", command=self.show_history).pack(side="left")
        ttk.Button(row, text="About", command=self.show_about).pack(side="left", padx=8)
        ttk.Checkbutton(row, text="Dark mode", variable=self.dark,
                        command=self.apply_theme).pack(side="left")
        self.convert_button = ttk.Button(row, text="Convert", command=self.start, default="active")
        self.convert_button.pack(side="right")
        self.cancel_button = ttk.Button(row, text="Cancel", command=self.cancel)
        self.cancel_button.pack(side="right", padx=8)
        self.set_status("Choose a file, drop one on this window, or paste a link.")

    def fit(self):
        """Adjust the height after rows or fonts changed, keeping the user's width."""
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        self.minsize(width, height)
        if self.state() != "zoomed":
            self.geometry(f"{max(width, self.winfo_width())}x{height}")

    def apply_theme(self):
        dark = self.dark.get()
        style = ttk.Style(self)
        # The native theme cannot be recolored, so dark mode uses a flat built-in one.
        style.theme_use("clam" if dark else "vista")
        if dark:
            c = DARK
            style.configure(".", background=c["bg"], foreground=c["fg"], bordercolor=c["line"],
                            lightcolor=c["bg"], darkcolor=c["bg"], troughcolor=c["field"],
                            fieldbackground=c["field"], insertcolor=c["fg"], focuscolor=c["muted"],
                            selectbackground=c["select"], selectforeground=c["fg"],
                            arrowcolor=c["fg"])
            style.map(".", foreground=[("disabled", "#777777")])
            style.configure("TButton", background=c["field"], padding=(10, 3))
            style.map("TButton", background=[("active", c["active"]), ("disabled", c["bg"])])
            for name in ("TCheckbutton", "TRadiobutton"):
                style.configure(name, indicatorbackground=c["field"], indicatorforeground=c["fg"])
                style.map(name, background=[("active", c["bg"])],
                          indicatorbackground=[("active", c["active"])])
            for name in ("TCombobox", "TEntry"):
                style.map(name, fieldbackground=[("readonly", c["field"]), ("disabled", c["bg"])],
                          foreground=[("disabled", "#777777")],
                          selectbackground=[("readonly", c["field"])],
                          selectforeground=[("readonly", c["fg"])])
            style.configure("TCombobox", background=c["field"])
            style.configure("TScrollbar", background=c["active"])
            style.map("TScrollbar", background=[("active", c["select"]), ("disabled", c["bg"])])
            style.configure("Horizontal.TProgressbar", background=c["bar"])
            style.configure("Treeview", background=c["field"], fieldbackground=c["field"])
            style.map("Treeview", background=[("selected", c["select"])],
                      foreground=[("selected", c["fg"])])
            style.configure("Treeview.Heading", background=c["bg"])
            style.map("Treeview.Heading", background=[("active", c["active"])])
        style.configure("Muted.TLabel", foreground=DARK["muted"] if dark else "#5a5a5a")
        background = DARK["bg"] if dark else style.lookup("TFrame", "background")
        self.configure(background=background)
        self.status_label.configure(background=background)
        self.color_status()
        listbox = ((DARK["field"], DARK["fg"], DARK["select"], DARK["fg"]) if dark else
                   ("SystemWindow", "SystemWindowText", "SystemHighlight", "SystemHighlightText"))
        for _, combo in self.combos.values():
            # The drop-down list is a classic Tk widget that themes do not reach.
            popdown = self.tk.call("ttk::combobox::PopdownWindow", combo)
            self.tk.call(f"{popdown}.f.l", "configure", "-background", listbox[0], "-foreground",
                         listbox[1], "-selectbackground", listbox[2], "-selectforeground", listbox[3])
        for window in (self, self.history_window):
            if window and window.winfo_exists():
                win.dark_title_bar(window, dark)
        self.fit()
        self.save_settings()

    # --- state --------------------------------------------------------------

    @staticmethod
    def rate_text(rate):
        return f"{rate} Hz" if rate else "Original"

    def options(self):
        number = lambda text: int(text.split()[0]) if text[0].isdigit() else 0
        return engine.Options(self.format.get(), number(self.bitrate.get()),
                              number(self.rate.get()), self.channels.get(),
                              self.resolution.get(), self.quality.get(), self.codec.get())

    def save_settings(self):
        data = {**vars(self.options()), "folder": self.folder.get(), "dark": self.dark.get()}
        if data != self.settings:
            self.settings = data
            store.save("settings.json", data)

    def combo_changed(self, event):
        event.widget.selection_clear()
        self.refresh()

    def format_changed(self):
        opt = self.options()  # also resets values the new format does not support
        self.rate.set(self.rate_text(opt.sample_rate))
        self.codec.set(opt.codec)
        if opt.is_video:
            shown = ["resolution", "quality", "codec"]
            codecs = engine.CODECS[opt.format]
            self.combos["codec"][1].configure(values=codecs)
        else:
            shown = ["bitrate"] * (opt.format in engine.LOSSY_AUDIO) + ["rate", "channels"]
            self.combos["rate"][1].configure(
                values=["Original"] + [f"{r} Hz" for r in engine.SAMPLE_RATES[opt.format]])
        self.settings_box.configure(text="Video settings" if opt.is_video else "Audio settings")
        for label, combo in self.combos.values():
            label.grid_remove()
            combo.grid_remove()
        for col, key in enumerate(shown):
            label, combo = self.combos[key]
            label.grid(row=0, column=col, sticky="w", padx=(0, 16))
            combo.grid(row=1, column=col, sticky="w", padx=(0, 16), pady=(2, 0))
        self.refresh()

    def refresh(self):
        """Bring labels and button states in line with the current input and options."""
        opt, busy, link = self.options(), bool(self.task), engine.is_url(self.source.get())
        if link != bool(self.link_row.grid_info()):
            if link:
                self.link_row.grid()
            else:
                self.link_row.grid_remove()
            self.fit()
        text = ""
        if self.info:
            text = engine.advice(self.info, opt)
            if not text:
                size = engine.estimate_size(self.info, opt)
                text = (f"Estimated output size: about {human_size(size)}" if size else
                        "The output size depends on the content and is shown while converting.")
        self.advice_label.configure(text=text)
        # The codec choice is pointless when there is only one.
        self.combos["codec"][1].configure(
            state="disabled" if busy or len(engine.CODECS.get(opt.format, ())) == 1 else "readonly")
        for key, (_, combo) in self.combos.items():
            if key != "codec":
                combo.configure(state="disabled" if busy else "readonly")
        for widget in (self.source_entry, self.browse_button, self.change_button,
                       self.allowed_box, *self.format_buttons):
            widget.state(["disabled" if busy else "!disabled"])
        usable = self.info and (self.info.has_video if opt.is_video else self.info.acodec)
        ready = self.allowed.get() if link else usable
        self.convert_button.state(["!disabled" if ready and not busy else "disabled"])
        self.check_button.state(["!disabled" if self.allowed.get() and not busy else "disabled"])
        self.cancel_button.state(["!disabled" if busy else "disabled"])
        self.save_settings()

    def set_status(self, text, error=False):
        self.status_error = error
        self.status_label.configure(text=text)
        self.color_status()

    def color_status(self):
        dark = self.dark.get()
        normal = DARK["fg"] if dark else "SystemWindowText"
        color = ("#ff9d94" if dark else "#a80000") if getattr(self, "status_error", 0) else normal
        self.status_label.configure(foreground=color)

    # --- worker threads -----------------------------------------------------

    def run_worker(self, work):
        """Run work() on a thread. Workers talk to the GUI only through self.events."""
        def target():
            try:
                work()
            finally:
                self.events.put(None)
        self.workers += 1
        threading.Thread(target=target, daemon=True).start()
        if self.workers == 1:  # poll only while something is running
            self.after(50, self.poll)

    def poll(self):
        while not self.events.empty():
            event = self.events.get()
            if event is None:
                self.workers -= 1
            else:
                event[0](*event[1:])
        if self.workers:
            self.after(80, self.poll)

    # --- input --------------------------------------------------------------

    def browse(self):
        path = filedialog.askopenfilename(parent=self, title="Choose an audio or video file",
                                          filetypes=FILE_TYPES)
        if path:
            self.open_path(os.path.normpath(path))

    def dropped(self, event):
        paths = self.tk.splitlist(event.data)
        if self.task or not paths:
            return
        if len(paths) > 1:
            self.set_status("Please drop one file at a time.", error=True)
        else:
            self.open_path(os.path.normpath(paths[0]))

    def open_path(self, path):
        self.source.set(path)
        self.source_entry.xview_moveto(1)

    def source_changed(self, *_):
        """A typed, pasted, browsed or dropped input: files are read right away,
        links only after the user has confirmed the permission and asked for it."""
        self.info = None
        self.probe_id += 1
        self.set_bar(0)
        self.allowed.set(False)
        self.name_label.configure(text="")
        self.detail_label.configure(text="")
        text = self.source.get().strip().strip('"')
        if engine.is_url(text):
            self.detail_label.configure(text="Supported: Internet Archive, Wikimedia Commons, "
                                             "media.ccc.de, and direct links to media files.")
            self.set_status("Confirm that you may download this media.")
        elif os.path.isfile(text):
            self.load_source()
        elif text:
            self.set_status("No file with this name was found.")
        else:
            self.set_status("Choose a file, drop one on this window, or paste a link.")
        self.refresh()

    def load_source(self):
        text = self.source.get().strip().strip('"')
        link = engine.is_url(text)
        if self.task or not text or (link and not self.allowed.get()):
            return
        self.probe_id += 1
        probe_id = self.probe_id
        self.set_status("Checking link…" if link else "Reading file…")

        def work():
            try:
                info = engine.link_info(text) if link else engine.probe(text)
                self.events.put((self.loaded, probe_id, info, None))
            except engine.MediaError as e:
                self.events.put((self.loaded, probe_id, None, str(e)))
            except Exception as e:  # e.g. a format change on a website
                self.events.put((self.loaded, probe_id, None, f"Unexpected error: {e}"))
        self.run_worker(work)

    def loaded(self, probe_id, info, error):
        if probe_id != self.probe_id or self.task:
            return
        self.info = info
        if error:
            self.name_label.configure(text="")
            self.detail_label.configure(text="")
            self.set_status(error, error=True)
        else:
            self.name_label.configure(text=info.path.name if info.path else info.title)
            self.detail_label.configure(text=describe(info))
            self.set_status(info.note or "Ready to convert.")
        self.refresh()

    # --- output folder ------------------------------------------------------

    def choose_folder(self):
        current = self.folder.get()
        path = filedialog.askdirectory(parent=self, title="Choose the output folder",
                                       initialdir=current if os.path.isdir(current) else None)
        if path:
            self.folder.set(os.path.normpath(path))
            self.save_settings()

    def open_folder(self):
        try:
            Path(self.folder.get()).mkdir(parents=True, exist_ok=True)
            os.startfile(self.folder.get())
        except OSError as e:
            self.set_status(f"The folder cannot be opened: {e.strerror}", error=True)

    # --- conversion ---------------------------------------------------------

    def start(self):
        if self.task:
            return
        source = self.source.get().strip().strip('"')
        opt, folder, put = self.options(), self.folder.get(), self.events.put
        task = self.task = engine.Task()
        self.probe_id += 1  # a link check still under way no longer matters
        self.stage, self.stage_start = "Starting…", time.monotonic()
        self.bar.configure(value=0)
        self.set_status(self.stage)
        self.refresh()

        def work():
            info = output = error = None
            try:
                info, output = engine.run_job(
                    source, opt, folder, task, lambda text: put((self.show_stage, text)),
                    lambda fraction, size: put((self.show_progress, fraction, size)))
            except engine.Cancelled:
                error = "Cancelled."
            except engine.MediaError as e:
                error = str(e)
            except Exception as e:
                error = f"Unexpected error: {e}"
            put((self.finished, task, source, opt, output, error))
        self.run_worker(work)

    def show_stage(self, text):
        self.stage, self.stage_start = text, time.monotonic()
        self.set_bar(None)
        self.set_status(text)

    def set_bar(self, fraction):
        if fraction is None:  # real progress is unknown, so do not pretend
            if str(self.bar["mode"]) != "indeterminate":
                self.bar.configure(mode="indeterminate")
                self.bar.start(20)
        else:
            if str(self.bar["mode"]) != "determinate":
                self.bar.stop()
                self.bar.configure(mode="determinate")
            self.bar.configure(value=fraction * 100)

    def show_progress(self, fraction, size):
        if not self.task or self.task.cancelled:
            return
        self.set_bar(fraction)
        text = self.stage
        if fraction is not None:
            text += f"  {fraction * 100:.0f}%"
            elapsed = time.monotonic() - self.stage_start
            if fraction > 0.02 and elapsed > 2 and fraction < 1:
                text += f"  |  about {human_time(elapsed / fraction - elapsed)} left"
        if size:
            text += f"  |  about {human_size(size)}"
        self.set_status(text)

    def cancel(self):
        if self.task:
            self.task.cancel()
            self.set_status("Cancelling…")
            self.cancel_button.state(["disabled"])

    def finished(self, task, source, opt, output, error):
        self.task = None
        self.set_bar(1 if output else 0)
        size = output.stat().st_size if output else 0
        # For links only the host is remembered, since addresses can contain private tokens.
        name = engine.urlsplit(source).hostname if engine.is_url(source) else Path(source).name
        result = "Done" if output else "Cancelled" if task.cancelled else "Failed"
        self.history.insert(0, {
            "time": time.strftime("%Y-%m-%d %H:%M"), "input": name, "format": opt.format.upper(),
            "result": result, "size": size, "output": str(output or "")})
        del self.history[store.HISTORY_LIMIT:]
        store.save("history.json", self.history)
        self.fill_history()
        if output:
            self.last_output = output
            self.set_status(f"Finished: {output.name} ({human_size(size)})")
            self.clear_notification()
            remove = win.notify(self, ICON, "Conversion finished", output.name)
            self.notification = self.after(8000, self.clear_notification), remove
        else:
            self.set_status(error, error=not task.cancelled)
        self.refresh()

    # --- history and about --------------------------------------------------

    def show_history(self):
        if self.history_window and self.history_window.winfo_exists():
            self.history_window.lift()
            self.history_window.focus_set()
            return
        window = self.history_window = tk.Toplevel(self)
        window.title("Conversion history")
        window.transient(self)
        frame = ttk.Frame(window, padding=12)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        columns = {"time": ("Date", 120), "input": ("Input", 260), "format": ("Format", 60),
                   "result": ("Result", 80), "size": ("Size", 80), "output": ("Output file", 260)}
        unit = self.winfo_fpixels("1i") / 96
        tree = self.tree = ttk.Treeview(frame, columns=tuple(columns), show="headings", height=14)
        ttk.Style(self).configure("Treeview", rowheight=int(22 * unit))
        for key, (title, width) in columns.items():
            tree.heading(key, text=title, anchor="w")
            tree.column(key, width=int(width * unit), stretch=key in ("input", "output"))
        tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(frame, command=tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=scroll.set)
        tree.bind("<Double-1>", lambda _: self.reveal())
        row = ttk.Frame(frame)
        row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        ttk.Button(row, text="Show in folder", command=self.reveal).pack(side="left")
        ttk.Button(row, text="Clear history", command=self.clear_history).pack(side="left", padx=8)
        ttk.Button(row, text="Close", command=window.destroy).pack(side="right")
        window.bind("<Escape>", lambda _: window.destroy())
        self.fill_history()
        win.dark_title_bar(window, self.dark.get())

    def fill_history(self):
        if not (self.history_window and self.history_window.winfo_exists()):
            return
        self.tree.delete(*self.tree.get_children())
        for i, h in enumerate(self.history):
            size = h.get("size")
            self.tree.insert("", "end", iid=str(i), values=(
                h.get("time", ""), h.get("input", ""), h.get("format", ""), h.get("result", ""),
                human_size(size) if isinstance(size, int) and size else "",
                Path(str(h.get("output", ""))).name))

    def reveal(self):
        chosen = self.tree.selection()
        path = Path(str(self.history[int(chosen[0])].get("output", ""))) if chosen else None
        if not path or not path.name:
            return
        if path.exists():
            win.reveal(path)
        else:
            messagebox.showinfo("Media Converter", "This file has been moved or deleted.",
                                parent=self.history_window)

    def clear_history(self):
        if self.history and messagebox.askyesno(
                "Media Converter", "Clear the conversion history? Your files are kept.",
                parent=self.history_window):
            self.history.clear()
            store.save("history.json", self.history)
            self.fill_history()

    def show_about(self):
        messagebox.showinfo("About Media Converter", (
            f"Media Converter {__version__}\n"
            "Free and open source, MIT License.\n\n"
            "Uses FFmpeg (GPL v3), yt-dlp (Unlicense), tkinterdnd2 (MIT) and Python (PSF). "
            "Their license texts are in the \"licenses\" folder of the application.\n\n"
            "Only download media that you own or have permission to use."), parent=self)

    def clear_notification(self):
        if self.notification:
            timer, remove = self.notification
            self.notification = None
            self.after_cancel(timer)
            remove()

    def destroy(self):
        self.clear_notification()
        super().destroy()

    def close(self):
        if self.task:
            if not messagebox.askyesno("Media Converter",
                                       "A conversion is running. Cancel it and quit?", parent=self):
                return
            if self.task:
                self.task.cancel()
                self.withdraw()
                self.wait_for_worker(time.monotonic() + 10)
                return
        self.destroy()

    def wait_for_worker(self, deadline):
        """Give the worker time to delete its temporary files."""
        if self.task and time.monotonic() < deadline:
            self.after(50, self.wait_for_worker, deadline)
        else:
            self.destroy()
