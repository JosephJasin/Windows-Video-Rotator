import importlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

NO_WINDOW = subprocess.CREATE_NO_WINDOW  # suppress console flicker on Windows


_app_root: "tk.Tk | None" = None


def _show_error_dialog(message: str):
    import traceback
    parent = _app_root if (_app_root and _app_root.winfo_exists()) else None
    win = tk.Toplevel(parent) if parent else tk.Tk()
    win.title("Unexpected Error")
    win.geometry("660x360")
    win.configure(bg="#f3f3f3")
    win.lift()
    win.focus_force()

    tk.Label(win, text="Something went wrong. Copy the error below and send it for help:",
             font=("Segoe UI", 10), bg="#f3f3f3").pack(padx=14, pady=(14, 6), anchor="w")

    frame = tk.Frame(win, bg="#f3f3f3")
    frame.pack(fill=tk.BOTH, expand=True, padx=14)
    sb = tk.Scrollbar(frame)
    sb.pack(side=tk.RIGHT, fill=tk.Y)
    txt = tk.Text(frame, font=("Consolas", 9), wrap=tk.WORD,
                  yscrollcommand=sb.set, bd=1, relief=tk.SOLID)
    txt.insert("1.0", message)
    txt.configure(state=tk.DISABLED)
    txt.pack(fill=tk.BOTH, expand=True)
    sb.config(command=txt.yview)

    btn = tk.Frame(win, bg="#f3f3f3")
    btn.pack(pady=10)
    tk.Button(btn, text="Copy to Clipboard",
              command=lambda: (win.clipboard_clear(), win.clipboard_append(message)),
              font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=8)
    tk.Button(btn, text="Close", command=win.destroy,
              font=("Segoe UI", 10)).pack(side=tk.LEFT, padx=8)

    if not parent:
        win.mainloop()


def _excepthook(exc_type, exc_value, exc_tb):
    import traceback
    msg = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    _show_error_dialog(msg)


sys.excepthook = _excepthook


def _ensure(package: str, import_name: str | None = None):
    name = import_name or package
    if importlib.util.find_spec(name) is None:
        print(f"Installing {package}…")
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", package],
            creationflags=NO_WINDOW,
        )


_ensure("Pillow", "PIL")

from PIL import Image, ImageTk  # noqa: E402

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


def load_config() -> dict:
    try:
        with open(CONFIG_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(updates: dict):
    data = load_config()
    data.update(updates)
    try:
        with open(CONFIG_FILE, "w") as f:
            json.dump(data, f)
    except Exception:
        pass


FFMPEG  = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".wmv", ".m4v", ".webm"}

# Thumbs are extracted once at max res; PIL handles display scaling.
EXTRACT_W, EXTRACT_H = 320, 180
THUMB_DEFAULT = 140
THUMB_MIN     = 80
THUMB_MAX     = 1000
THUMB_STEP    = 20


# ── Thumbnail extraction (pipe → PIL, no temp files) ──────────────────────────

def extract_thumb(video_path: str) -> "Image.Image | None":
    if not FFMPEG:
        return None
    try:
        r = subprocess.run(
            [
                FFMPEG,
                "-ss", "00:00:01",
                "-i", video_path,
                "-vframes", "1",
                "-vf", (
                    f"scale={EXTRACT_W}:{EXTRACT_H}:force_original_aspect_ratio=decrease,"
                    f"pad={EXTRACT_W}:{EXTRACT_H}:(ow-iw)/2:(oh-ih)/2:color=black"
                ),
                "-f", "image2pipe",
                "-vcodec", "png",
                "pipe:1",
            ],
            capture_output=True,
            timeout=15,
            creationflags=NO_WINDOW,
        )
        if r.returncode == 0 and r.stdout:
            img = Image.open(io.BytesIO(r.stdout))
            img.load()
            return img
    except Exception:
        pass
    return None


def _fmt_size(path: str) -> str:
    try:
        b = os.path.getsize(path)
        for unit in ("B", "KB", "MB", "GB"):
            if b < 1024:
                return f"{b:.1f} {unit}" if unit != "B" else f"{b} B"
            b /= 1024
        return f"{b:.1f} TB"
    except Exception:
        return ""


THEMES = {
    "light": {
        "bg":         "#f3f3f3",
        "fg":         "#1a1a1a",
        "fg2":        "#777",
        "canvas_bg":  "white",
        "row_even":   "white",
        "row_odd":    "#f6f6f6",
        "row_fg":     "#1a1a1a",
        "row_fg_sel": "white",
        "ph":         "#e0e0e0",
        "ph_sel":     "#c2dcf0",
        "ph_text":    "#bbb",
        "sep":        "#e0e0e0",
        "border":     "#d0d0d0",
        "size_fg":    "#999",
        "size_fg_sel":"#aec6e8",
        "ttk":        "vista",
    },
    "dark": {
        "bg":         "#1e1e1e",
        "fg":         "#e0e0e0",
        "fg2":        "#aaa",
        "canvas_bg":  "#252525",
        "row_even":   "#252525",
        "row_odd":    "#2d2d2d",
        "row_fg":     "#e0e0e0",
        "row_fg_sel": "white",
        "ph":         "#3a3a3a",
        "ph_sel":     "#1a4a7a",
        "ph_text":    "#666",
        "sep":        "#3a3a3a",
        "border":     "#444",
        "size_fg":    "#777",
        "size_fg_sel":"#aec6e8",
        "ttk":        "clam",
    },
}


# ── Scrollable thumbnail list ─────────────────────────────────────────────────

class ThumbnailList(tk.Frame):
    def __init__(self, parent, on_select, on_open=None,
                 thumb_w: int = THUMB_DEFAULT, theme: dict = THEMES["light"], **kw):
        super().__init__(parent, **kw)
        self.on_select = on_select
        self.on_open   = on_open
        self.theme     = theme
        self._items: list[tuple[str, str, object | None, object | None]] = []
        self._sel    = -1
        self._photos: list = []
        self.thumb_w = thumb_w
        self.thumb_h = int(thumb_w * 9 / 16)
        self.row_h   = self.thumb_h + 10

        self.canvas = tk.Canvas(self, bg=theme["canvas_bg"], highlightthickness=1,
                                highlightbackground=theme["border"])
        sb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.canvas.bind("<Configure>",  lambda _: self._redraw())
        self.canvas.bind("<Button-1>",        self._on_click)
        self.canvas.bind("<Double-Button-1>", self._on_double_click)
        self.canvas.bind("<MouseWheel>",
                         lambda e: self.canvas.yview_scroll(-(e.delta // 120), "units"))

    def load(self, items: list[tuple[str, str]]):
        # tuple: (name, path, size_str, pil_img, photo)
        self._items = [(n, p, _fmt_size(p), None, None) for n, p in items]
        self._sel = -1
        self._photos.clear()
        self._redraw()

    def set_thumb(self, idx: int, pil_img: "Image.Image"):
        if 0 <= idx < len(self._items):
            n, p, sz, _, _ = self._items[idx]
            photo = self._make_photo(pil_img)
            self._items[idx] = (n, p, sz, pil_img, photo)
            self._photos.append(photo)
            self._draw_row(idx)

    def set_thumb_size(self, new_w: int):
        self.thumb_w = new_w
        self.thumb_h = int(new_w * 9 / 16)
        self.row_h   = self.thumb_h + 10
        new_photos = []
        for i, (n, p, sz, pil_img, _) in enumerate(self._items):
            photo = self._make_photo(pil_img) if pil_img else None
            self._items[i] = (n, p, sz, pil_img, photo)
            if photo:
                new_photos.append(photo)
        self._photos = new_photos
        self._redraw()

    def refresh_size(self, idx: int):
        if 0 <= idx < len(self._items):
            n, p, _, pil_img, photo = self._items[idx]
            self._items[idx] = (n, p, _fmt_size(p), pil_img, photo)
            self._draw_row(idx)

    def select_offset(self, delta: int) -> str | None:
        """Move selection by delta steps, scroll into view, return new path or None."""
        if not self._items:
            return None
        self._sel = max(0, min(len(self._items) - 1,
                               (self._sel if self._sel >= 0 else -1) + delta))
        self._redraw()
        # Scroll so the selected row is visible
        total = len(self._items) * self.row_h
        top   = self._sel * self.row_h
        self.canvas.yview_moveto(top / total)
        return self._items[self._sel][1]

    def set_theme(self, theme: dict):
        self.theme = theme
        self.canvas.configure(bg=theme["canvas_bg"],
                              highlightbackground=theme["border"])
        self._redraw()

    def get_selected(self) -> str | None:
        return self._items[self._sel][1] if 0 <= self._sel < len(self._items) else None

    def _make_photo(self, pil_img: "Image.Image") -> "ImageTk.PhotoImage":
        return ImageTk.PhotoImage(pil_img.resize((self.thumb_w, self.thumb_h), Image.LANCZOS))

    def _canvas_width(self) -> int:
        return max(self.canvas.winfo_width(), 300)

    def _redraw(self):
        self.canvas.delete("all")
        for i in range(len(self._items)):
            self._draw_row(i)
        total = max(len(self._items) * self.row_h, 1)
        self.canvas.configure(scrollregion=(0, 0, self._canvas_width(), total))

    def _draw_row(self, i: int):
        t   = self.theme
        w   = self._canvas_width()
        y0  = i * self.row_h
        yc  = y0 + self.row_h // 2
        sel = (i == self._sel)

        bg  = "#0078d4" if sel else (t["row_even"] if i % 2 == 0 else t["row_odd"])
        fg  = t["row_fg_sel"] if sel else t["row_fg"]
        ph  = t["ph_sel"]     if sel else t["ph"]
        tag = f"r{i}"
        self.canvas.delete(tag)

        self.canvas.create_rectangle(0, y0, w, y0 + self.row_h,
                                     fill=bg, outline="", tags=tag)
        self.canvas.create_line(0, y0 + self.row_h - 1, w, y0 + self.row_h - 1,
                                fill=t["sep"], tags=tag)

        tx = 8
        name, _, sz, _, photo = self._items[i]
        if photo:
            self.canvas.create_image(tx + self.thumb_w // 2, yc, image=photo, tags=tag)
        else:
            self.canvas.create_rectangle(tx, y0 + 5, tx + self.thumb_w, y0 + self.row_h - 5,
                                         fill=ph, outline="", tags=tag)
            self.canvas.create_text(tx + self.thumb_w // 2, yc,
                                    text="…", fill=t["ph_text"],
                                    font=("Segoe UI", 16), tags=tag)

        text_x = tx + self.thumb_w + 14
        self.canvas.create_text(text_x, yc - 9, text=name, anchor=tk.W,
                                fill=fg, font=("Segoe UI", 10), tags=tag)
        self.canvas.create_text(text_x, yc + 9, text=sz, anchor=tk.W,
                                fill=t["size_fg_sel"] if sel else t["size_fg"],
                                font=("Segoe UI", 8), tags=tag)

    def _on_click(self, event):
        y   = self.canvas.canvasy(event.y)
        idx = int(y // self.row_h)
        if 0 <= idx < len(self._items):
            self._sel = idx
            self._redraw()
            self.on_select(self._items[idx][1])

    def _on_double_click(self, event):
        y   = self.canvas.canvasy(event.y)
        idx = int(y // self.row_h)
        if 0 <= idx < len(self._items) and self.on_open:
            self.on_open(self._items[idx][1])


# ── Main app ──────────────────────────────────────────────────────────────────

class App:
    def __init__(self, root: tk.Tk):
        self.root          = root
        self.root.title("Video Rotator")
        self.root.geometry("700x560")
        self.root.minsize(520, 400)
        self.root.configure(bg="#f3f3f3")

        self.folder_path:   str | None = None
        self.selected_path: str | None = None
        self.processing = False
        self._dark  = False
        self._theme = THEMES["light"]
        self.style  = ttk.Style()

        self._build_ui()

        if not FFMPEG:
            self._status("FFmpeg not found — run: winget install ffmpeg", error=True)

        # Restore saved settings
        cfg = load_config()

        saved_zoom = cfg.get("thumb_size", THUMB_DEFAULT)
        saved_zoom = max(THUMB_MIN, min(THUMB_MAX, saved_zoom))
        self._size_var.set(saved_zoom)
        self._size_lbl.configure(text=f"{saved_zoom}px")
        self.thumb_list.set_thumb_size(saved_zoom)

        self._apply_theme("dark" if cfg.get("dark_mode") else "light")

        last = cfg.get("last_folder")
        if last and os.path.isdir(last):
            self.folder_path = last
            short = last if len(last) <= 58 else "…" + last[-56:]
            self.folder_lbl.configure(text=short, fg=self._theme["fg"])
            self._load_folder()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _build_ui(self):
        bar = tk.Frame(self.root, bg="#0078d4", height=48)
        bar.pack(fill=tk.X)
        bar.pack_propagate(False)
        tk.Label(bar, text="Video Rotator", font=("Segoe UI", 14, "bold"),
                 bg="#0078d4", fg="white").pack(side=tk.LEFT, padx=16, pady=10)
        self._theme_btn = tk.Button(bar, text="Dark Mode", font=("Segoe UI", 9),
                                    bg="#0078d4", fg="white", relief=tk.FLAT,
                                    activebackground="#005a9e", activeforeground="white",
                                    cursor="hand2", command=self._toggle_theme)
        self._theme_btn.pack(side=tk.RIGHT, padx=12)

        top = ttk.Frame(self.root)
        top.pack(fill=tk.X, padx=16, pady=10)

        self.open_btn    = ttk.Button(top, text="Open Folder", width=13,
                                      command=self._open_folder)
        self.refresh_btn = ttk.Button(top, text="↻ Refresh",  width=10,
                                      command=self._load_folder)
        self.open_btn.pack(side=tk.LEFT)
        self.refresh_btn.pack(side=tk.LEFT, padx=(6, 0))

        self.folder_lbl = tk.Label(top, text="No folder selected",
                                   fg="#777", bg="#f3f3f3", font=("Segoe UI", 10))
        self.folder_lbl.pack(side=tk.LEFT, padx=12)

        # Thumbnail size slider
        slider_row = ttk.Frame(self.root)
        slider_row.pack(fill=tk.X, padx=16, pady=(0, 6))
        tk.Label(slider_row, text="Thumbnail size:", font=("Segoe UI", 9),
                 fg="#666", bg="#f3f3f3").pack(side=tk.LEFT)
        self._slider_after = None
        self._size_var = tk.IntVar(value=THUMB_DEFAULT)
        slider = ttk.Scale(slider_row, from_=THUMB_MIN, to=THUMB_MAX,
                           orient=tk.HORIZONTAL, length=180,
                           variable=self._size_var,
                           command=self._on_slider)
        slider.pack(side=tk.LEFT, padx=(8, 4))
        self._size_lbl = tk.Label(slider_row, text=f"{THUMB_DEFAULT}px",
                                  font=("Segoe UI", 9), fg="#666", bg="#f3f3f3", width=5)
        self._size_lbl.pack(side=tk.LEFT)

        self.root.bind("<Control-equal>",  lambda e: self._zoom(+THUMB_STEP))
        self.root.bind("<Control-plus>",   lambda e: self._zoom(+THUMB_STEP))
        self.root.bind("<Control-minus>",  lambda e: self._zoom(-THUMB_STEP))
        self.root.bind("<Up>",    lambda e: self._navigate(-1))
        self.root.bind("<Left>",  lambda e: self._navigate(-1))
        self.root.bind("<Down>",  lambda e: self._navigate(+1))
        self.root.bind("<Right>", lambda e: self._navigate(+1))

        self.thumb_list = ThumbnailList(self.root, on_select=self._on_select,
                                        on_open=self._open_video,
                                        thumb_w=THUMB_DEFAULT,
                                        theme=THEMES["light"], bg="#f3f3f3")
        self.thumb_list.pack(fill=tk.BOTH, expand=True, padx=16)

        btn_row = ttk.Frame(self.root)
        btn_row.pack(pady=12)

        self.ccw_btn = ttk.Button(btn_row, text="↺   Rotate 90° Counter-Clockwise",
                                  width=33, command=lambda: self._start("ccw"))
        self.cw_btn  = ttk.Button(btn_row, text="↻   Rotate 90° Clockwise",
                                  width=27, command=lambda: self._start("cw"))
        self.ccw_btn.pack(side=tk.LEFT, padx=8)
        self.cw_btn.pack(side=tk.LEFT,  padx=8)

        self.progress = ttk.Progressbar(self.root, mode="indeterminate", length=660)
        self.progress.pack(padx=16, pady=(0, 4))

        self.status_var = tk.StringVar()
        self.status_lbl = tk.Label(self.root, textvariable=self.status_var,
                                   font=("Segoe UI", 9), fg="#555", bg="#f3f3f3")
        self.status_lbl.pack(pady=(0, 8))

    # ── Folder ────────────────────────────────────────────────────────────────

    def _open_folder(self):
        folder = filedialog.askdirectory(title="Select folder containing videos")
        if folder:
            self.folder_path = folder
            short = folder if len(folder) <= 58 else "…" + folder[-56:]
            self.folder_lbl.configure(text=short, fg=self._theme["fg"])
            save_config({"last_folder": folder})
            self._load_folder()

    def _load_folder(self):
        if not self.folder_path:
            return
        files = sorted(
            f for f in os.listdir(self.folder_path)
            if os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS
        )
        items = [(f, os.path.join(self.folder_path, f)) for f in files]
        self.thumb_list.load(items)

        if not files:
            self._status("No video files found in this folder.")
            return

        self._status(f"Loading thumbnails for {len(files)} video(s)…")
        threading.Thread(target=self._thumb_worker, args=(items,), daemon=True).start()

    def _thumb_worker(self, items: list[tuple[str, str]]):
        for idx, (name, path) in enumerate(items):
            img = extract_thumb(path)
            if img:
                # ImageTk.PhotoImage must be created on the main thread
                self.root.after(0, self._apply_thumb, idx, img)

    def _apply_zoom(self, w: int):
        self._size_lbl.configure(text=f"{w}px")
        if self._slider_after:
            self.root.after_cancel(self._slider_after)
        self._slider_after = self.root.after(120, self._commit_zoom, w)

    def _commit_zoom(self, w: int):
        self.thumb_list.set_thumb_size(w)
        save_config({"thumb_size": w})

    def _on_slider(self, _):
        self._apply_zoom(int(self._size_var.get()))

    def _zoom(self, delta: int):
        w = max(THUMB_MIN, min(THUMB_MAX, int(self._size_var.get()) + delta))
        self._size_var.set(w)
        self._apply_zoom(w)

    def _apply_thumb(self, idx: int, img: "Image.Image"):
        try:
            self.thumb_list.set_thumb(idx, img)
        except Exception:
            pass

    # ── Selection & rotation ──────────────────────────────────────────────────

    def _toggle_theme(self):
        self._apply_theme("light" if self._dark else "dark")
        save_config({"dark_mode": self._dark})

    def _apply_theme(self, mode: str):
        t = THEMES[mode]
        self._theme = t
        self._dark  = (mode == "dark")

        # ttk style
        self.style.theme_use(t["ttk"])
        self.style.configure("TButton", font=("Segoe UI", 10))
        if mode == "dark":
            self.style.configure("TButton",      background="#3a3a3a", foreground="#e0e0e0",
                                 bordercolor="#555", focuscolor="none")
            self.style.map("TButton",            background=[("active", "#4a4a4a")])
            self.style.configure("TFrame",       background=t["bg"])
            self.style.configure("TLabel",       background=t["bg"], foreground=t["fg"])
            self.style.configure("TScale",       background=t["bg"], troughcolor="#3a3a3a")
            self.style.configure("TProgressbar", troughcolor="#3a3a3a", background="#0078d4")
            self.style.configure("Vertical.TScrollbar",
                                 background="#3a3a3a", troughcolor="#252525",
                                 arrowcolor="#aaa", bordercolor=t["bg"])
        else:
            self.style.configure("TFrame", background=t["bg"])
            self.style.configure("TLabel", background=t["bg"], foreground=t["fg"])

        bg, fg, fg2 = t["bg"], t["fg"], t["fg2"]

        # Root and static widgets
        self.root.configure(bg=bg)

        for w in (self.folder_lbl, self.status_lbl, self._size_lbl):
            w.configure(bg=bg, fg=fg2)
        self.folder_lbl.configure(fg=fg)

        # Toggle button label
        self._theme_btn.configure(text="Light Mode" if self._dark else "Dark Mode")

        # Thumbnail list
        self.thumb_list.configure(bg=bg)
        self.thumb_list.set_theme(t)

    def _navigate(self, delta: int):
        path = self.thumb_list.select_offset(delta)
        if path:
            self._on_select(path)

    def _on_select(self, path: str):
        self.selected_path = path
        self._status(f"Selected: {os.path.basename(path)}")

    def _open_video(self, path: str):
        os.startfile(path)

    def _start(self, direction: str):
        if not self.folder_path:
            messagebox.showwarning("No Folder", "Open a folder first.")
            return
        if not self.selected_path:
            messagebox.showwarning("No Selection", "Click a video to select it first.")
            return
        if not FFMPEG:
            messagebox.showerror("FFmpeg Missing", "FFmpeg not found.\nRun: winget install ffmpeg")
            return
        if self.processing:
            return

        self.processing = True
        self._buttons(False)
        self.progress.start(10)
        self._status(f"Rotating {os.path.basename(self.selected_path)}…")
        threading.Thread(target=self._rotate,
                         args=(self.selected_path, direction), daemon=True).start()

    def _rotate(self, src: str, direction: str):
        base, ext = os.path.splitext(src)
        tmp = base + ".rotating.tmp" + ext
        # transpose=1 → 90° CW,  transpose=2 → 90° CCW
        transpose = "1" if direction == "cw" else "2"
        try:
            stat = os.stat(src)
            r = subprocess.run(
                [FFMPEG, "-i", src,
                 "-vf", f"transpose={transpose}",
                 "-c:v", "libx264", "-crf", "18", "-preset", "fast",
                 "-c:a", "copy",
                 "-metadata:s:v:0", "rotate=0",
                 "-y", tmp],
                capture_output=True, text=True,
                creationflags=NO_WINDOW,
            )
            if r.returncode != 0:
                raise RuntimeError(r.stderr[-500:])
            os.replace(tmp, src)
            os.utime(src, (stat.st_atime, stat.st_mtime))  # restore original timestamps
            self.root.after(0, self._done, True, os.path.basename(src), src)
        except Exception as exc:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            self.root.after(0, self._done, False, str(exc), None)

    def _done(self, ok: bool, name_or_err: str, src: str | None):
        self.processing = False
        self.progress.stop()
        self._buttons(True)
        if ok:
            self._status(f"Done — {name_or_err} rotated in place (lossless).", success=True)
            if src:
                items = self.thumb_list._items
                for idx, (n, p, *_) in enumerate(items):
                    if p == src:
                        self.thumb_list.refresh_size(idx)
                        threading.Thread(target=self._refresh_thumb,
                                         args=(idx, src), daemon=True).start()
                        break
        else:
            self._status("Rotation failed.", error=True)
            messagebox.showerror("Error", name_or_err)

    def _refresh_thumb(self, idx: int, video_path: str):
        img = extract_thumb(video_path)
        if img:
            self.root.after(0, self._apply_thumb, idx, img)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _status(self, text: str, error=False, success=False):
        self.status_var.set(text)
        self.status_lbl.configure(
            fg="#c0392b" if error else "#27ae60" if success else "#555"
        )

    def _buttons(self, enabled: bool):
        s = tk.NORMAL if enabled else tk.DISABLED
        for b in (self.cw_btn, self.ccw_btn, self.open_btn, self.refresh_btn):
            b.configure(state=s)


def main():
    global _app_root
    root = tk.Tk()
    _app_root = root
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
