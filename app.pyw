import base64
import math
import os
import tempfile
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from image_crop import crop_image
from media import (
    clip_stem, image_extension, image_stem, preview, probe, read_settings, save_clip, save_image,
    scaled_size, start_playback_copy, write_settings,
)
from windows_drop import FileDropTarget
from windows_player import ERROR, MEDIA_ITEM_SET, PAUSE, PLAY, PLAYBACK_ENDED, POSITION_SET, STOP, WindowsPlayer


APP_DIR = Path(__file__).resolve().parent
BACKGROUND = "#101923"
SURFACE = "#182533"
WELL = "#0b121a"
TEXT = "#edf4fb"
MUTED = "#a4b6c7"
ACCENT = "#9ce4ce"
IMAGE_MAX_PERCENT = 300
# Choose / Use Default and Save Settings / Export share these columns, so
# all four buttons line up as a 2 × 2 block at the bottom right.
ACTION_BUTTON_WIDTH = 128
ACTION_BUTTON_GAP = 8


def timecode(seconds):
    minutes, milliseconds = divmod(round(seconds * 1000), 60_000)
    hours, minutes = divmod(minutes, 60)
    seconds, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{milliseconds:03d}"


def prepare_image(path):
    return probe(path), preview(path, 860, 460)


class MediaTools(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Media Tools")
        self.geometry("950x775")
        self.minsize(800, 710)
        self.configure(background=BACKGROUND)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.settings_path = APP_DIR / "settings.json"
        self.settings = read_settings(self.settings_path)
        self.settings_status = tk.StringVar()
        self.settings_status_after = None
        self.saved_trim = self.settings.get("video_trim")
        self.styles()

        header = ttk.Frame(self, padding=(24, 18, 24, 12))
        header.pack(fill="x")
        ttk.Label(header, text="Media Tools", style="Title.TLabel").pack(anchor="w")

        tabs = ttk.Notebook(self)
        tabs.pack(fill="both", expand=True, padx=24, pady=(0, 18))
        self.image = ImageTab(tabs, self)
        self.video = VideoTab(tabs, self)
        tabs.add(self.image, text="Image")
        tabs.add(self.video, text="Video")

    def styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", background=BACKGROUND, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 23, "bold"))
        style.configure("Card.TFrame", background=SURFACE)
        for name, color, font in (
            ("Card", TEXT, ("Segoe UI", 10)), ("Muted", MUTED, ("Segoe UI", 9)),
            ("Hint", MUTED, ("Segoe UI", 9)), ("Heading", TEXT, ("Segoe UI", 10, "bold")),
            ("Value", ACCENT, ("Consolas", 13, "bold")),
        ):
            style.configure(f"{name}.TLabel", background=BACKGROUND if name == "Muted" else SURFACE,
                            foreground=color, font=font)
        style.configure("TNotebook", borderwidth=0, background=BACKGROUND, tabmargins=(0, 0, 0, 0))
        style.configure("TNotebook.Tab", background=BACKGROUND, foreground=MUTED, padding=(24, 8))
        style.map("TNotebook.Tab", background=[("selected", SURFACE), ("active", "#26394a")],
                  foreground=[("selected", TEXT)], padding=[("selected", (32, 12))],
                  font=[("selected", ("Segoe UI", 12, "bold"))])
        style.configure("TButton", background="#27394a", foreground=TEXT, bordercolor="#3d5366",
                        lightcolor="#27394a", darkcolor="#27394a", padding=(11, 6))
        style.map("TButton", background=[("disabled", "#202d39"), ("active", "#394e61")],
                  foreground=[("disabled", "#8393a4")])
        style.configure("Action.TButton", background=ACCENT, foreground=WELL, bordercolor=ACCENT,
                        lightcolor=ACCENT, darkcolor=ACCENT)
        style.map("Action.TButton", background=[("disabled", "#344958"), ("active", "#bbf4e2")],
                  foreground=[("disabled", MUTED)])
        style.configure("OriginalSize.TButton", background=SURFACE, foreground=MUTED, bordercolor="#38505c",
                        lightcolor=SURFACE, darkcolor=SURFACE, font=("Segoe UI", 9), padding=(5, 1))
        style.map("OriginalSize.TButton", background=[("pressed", "#23443e"), ("active", "#203940"), ("focus", "#203940")],
                  foreground=[("active", ACCENT), ("focus", ACCENT)],
                  bordercolor=[("active", ACCENT), ("focus", ACCENT)])
        style.configure("TEntry", fieldbackground=WELL, foreground=TEXT, insertcolor=TEXT,
                        bordercolor="#3d5366", lightcolor=WELL, darkcolor=WELL, padding=(7, 4))
        style.map("TEntry", fieldbackground=[("disabled", SURFACE)], bordercolor=[("focus", ACCENT)])
        style.configure("Horizontal.TScale", background=ACCENT, troughcolor="#375166",
                        bordercolor=SURFACE, lightcolor=ACCENT, darkcolor=ACCENT,
                        sliderlength=24, sliderthickness=18)
        style.map("Horizontal.TScale", background=[("disabled", "#647589"), ("active", "#bbf4e2")])

    def save_settings(self):
        trim = self.saved_trim
        if self.video.source and self.video.info:
            trim = {"source": str(self.video.source), "start": self.video.start.get(), "end": self.video.end.get()}
        settings = {
            "image_folder": self.image.output.get(), "image_scale": round(self.image.percent.get()),
            "image_lock_enabled": self.image.locked,
            "image_lock_width": self.image.locked_size[0] if self.image.locked_size else None,
            "image_lock_height": self.image.locked_size[1] if self.image.locked_size else None,
            "video_folder": self.video.output.get(), "video_trim": trim,
        }
        try:
            write_settings(self.settings_path, settings)
        except OSError as error:
            messagebox.showerror("Could not save settings", str(error), parent=self)
            return
        self.saved_trim = trim
        if self.settings_status_after is not None:
            self.after_cancel(self.settings_status_after)
        self.settings_status.set("Settings saved")

        def clear_settings_status():
            self.settings_status_after = None
            if self.settings_status.get() == "Settings saved":
                self.settings_status.set("")

        self.settings_status_after = self.after(3000, clear_settings_status)

    def close(self):
        if self.image.exporting or self.video.exporting:
            messagebox.showinfo("Export in progress", "The window can be closed when the export finishes.", parent=self)
            return
        if self.image.crop_dialog:
            if self.image.crop_dialog.busy:
                return
            self.image.crop_dialog.close()
        self.image.cropped = None
        for tab in (self.image, self.video):
            if tab.drop_target:
                tab.drop_target.close()
        self.video.close_playback()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.destroy()


class MediaTab(ttk.Frame):
    def __init__(self, parent, app, kind, file_types, export_label, export_extension=""):
        super().__init__(parent, style="Card.TFrame", padding=18)
        self.app = app
        self.source = None
        self.info = None
        self.loading = False
        self.exporting = False
        self.drop_target = None
        self.file_types = file_types
        self.default_folder = APP_DIR / f"{kind} Output"
        saved_folder = app.settings.get(f"{kind.lower()}_folder")
        self.output = tk.StringVar(value=saved_folder if isinstance(saved_folder, str) else "")
        self.source_name = tk.StringVar(value=f"No {kind.lower()} selected")
        self.source_name_limit = 78
        self.status = tk.StringVar()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self.source_row = ttk.Frame(self, style="Card.TFrame")
        self.source_row.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.open_button = ttk.Button(self.source_row, text=f"Open {kind}…", command=self.open_file)
        self.open_button.pack(side="left")
        ttk.Label(self.source_row, textvariable=self.source_name, style="Heading.TLabel").pack(side="left", padx=12)

        output_row = ttk.Frame(self, style="Card.TFrame")
        output_row.grid(row=3, column=0, sticky="ew", pady=(13, 0))
        output_row.grid_columnconfigure(0, weight=1)
        output_row.grid_columnconfigure(1, minsize=ACTION_BUTTON_WIDTH)
        output_row.grid_columnconfigure(2, minsize=ACTION_BUTTON_WIDTH)
        ttk.Label(output_row, text="Output folder", style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        self.folder_display = ttk.Label(output_row, style="Hint.TLabel", wraplength=450)
        self.folder_display.grid(row=1, column=0, sticky="w")
        ttk.Button(output_row, text="Choose…", command=self.choose_folder).grid(
            row=0, column=1, rowspan=2, sticky="ew", padx=(0, ACTION_BUTTON_GAP),
        )
        ttk.Button(output_row, text="Use Default", command=self.reset_folder).grid(
            row=0, column=2, rowspan=2, sticky="ew",
        )
        self.update_folder_label()

        export_area = ttk.Frame(self, style="Card.TFrame")
        export_area.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        export_area.grid_columnconfigure(0, weight=1)
        export_area.grid_columnconfigure(2, minsize=ACTION_BUTTON_WIDTH)
        export_area.grid_columnconfigure(3, minsize=ACTION_BUTTON_WIDTH)
        ttk.Label(export_area, textvariable=app.settings_status, style="Hint.TLabel").grid(
            row=0, column=1, sticky="e", padx=(0, 10),
        )
        ttk.Button(export_area, text="Save Settings", command=app.save_settings).grid(
            row=0, column=2, sticky="ew", padx=(0, ACTION_BUTTON_GAP),
        )
        self.export_button = ttk.Button(export_area, text=export_label, command=self.export, style="Action.TButton")
        self.export_button.grid(row=0, column=3, sticky="ew")
        self.export_button.state(["disabled"])
        ttk.Label(export_area, textvariable=self.status, style="Hint.TLabel", wraplength=530).grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(4, 0),
        )

        self.export_name = tk.StringVar()
        self.export_extension = tk.StringVar(value=export_extension)
        name_row = ttk.Frame(export_area, style="Card.TFrame")
        name_row.grid(row=0, column=0, sticky="w", padx=(0, 12))
        ttk.Label(name_row, text="File name", style="Heading.TLabel").pack(side="left", padx=(0, 8))
        self.name_entry = ttk.Entry(name_row, textvariable=self.export_name, width=32)
        self.name_entry.pack(side="left")
        self.name_entry.state(["disabled"])
        ttk.Label(name_row, textvariable=self.export_extension, style="Hint.TLabel").pack(side="left", padx=(6, 0))

    @property
    def folder(self):
        return Path(self.output.get()) if self.output.get() else self.default_folder

    def update_folder_label(self):
        self.folder_display.configure(text=str(self.folder))

    def choose_folder(self):
        folder = filedialog.askdirectory(parent=self.app, initialdir=self.folder if self.folder.is_dir() else APP_DIR)
        if folder:
            self.output.set(folder)
            self.update_folder_label()

    def reset_folder(self):
        self.output.set("")
        self.update_folder_label()

    def connect_drop(self, widget, on_hover, additional_widgets=()):
        try:
            self.drop_target = FileDropTarget(widget, self.can_load, on_hover, self.load_file, additional_widgets)
        except OSError:
            pass

    def can_load(self):
        return not (self.loading or self.exporting)

    def submit(self, task, on_success, on_error):
        future = self.app.pool.submit(task)

        def check_result():
            if not future.done():
                self.after(50, check_result)
                return
            try:
                result = future.result()
            except Exception as error:
                on_error(error)
            else:
                on_success(result)

        self.after(50, check_result)

    def open_file(self):
        filename = filedialog.askopenfilename(parent=self.app, filetypes=self.file_types)
        if filename:
            self.load_file(filename)

    def load_file(self, filename):
        if not self.can_load():
            return
        source = Path(filename)
        if not source.is_file():
            self.status.set("Choose a file to open")
            return
        self.loading = True
        self.open_button.state(["disabled"])
        self.export_button.state(["disabled"])
        self.status.set(f"Opening {source.name}…")

        def loaded(result):
            self.source = source
            self.source_name.set(short_name(source.name, self.source_name_limit))
            self.status.set("")
            self.show_source(result)
            self.loading = False
            self.open_button.state(["!disabled"])
            self.name_entry.state(["!disabled"])
            self.export_button.state(["!disabled"])

        def failed(error):
            self.loading = False
            self.open_button.state(["!disabled"])
            if self.info:
                self.export_button.state(["!disabled"])
            self.status.set("Could not open the file")
            messagebox.showerror("Could not open file", str(error), parent=self.app)

        self.submit(lambda: self.inspect(source), loaded, failed)

    def export(self):
        task = self.export_task()
        self.exporting = True
        self.open_button.state(["disabled"])
        self.export_button.state(["disabled"])
        self.status.set("Exporting…")

        def finished():
            self.exporting = False
            self.open_button.state(["!disabled"])
            self.export_button.state(["!disabled"])

        def succeeded(path):
            finished()
            self.status.set(f"Saved {short_name(path.name, 67)}")

        def failed(error):
            finished()
            self.status.set("Export failed")
            messagebox.showerror("Export failed", str(error), parent=self.app)

        self.submit(task, succeeded, failed)

    def preview_well(self, parent, text):
        return tk.Label(parent, text=text, background=WELL, foreground=MUTED, font=("Segoe UI", 10))

    def show_png(self, label, data):
        label.photo = tk.PhotoImage(master=self, data=base64.b64encode(data), format="png")
        label.configure(image=label.photo, text="")


def short_name(name, limit):
    return name if len(name) <= limit else f"{name[:limit - 13]}…{name[-12:]}"


class ImagePreview(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, background=WELL, highlightthickness=2, highlightbackground="#344a5b",
                         width=1, height=1)
        self.bitmap = self.create_image(0, 0)
        self.prompt = self.create_text(0, 0, text="Drop an image here", fill=MUTED, font=("Segoe UI", 12))
        self.photo = None
        self.pixels = None
        self.original_size = (0, 0)
        self.rendered_size = None
        self.percent = 100
        self.hovering = False
        self.pending = None
        self.bind("<Configure>", self.queue_render)

    def set_image(self, png):
        original = tk.PhotoImage(master=self, data=base64.b64encode(png), format="png")
        # Tk converts the thumbnail to RGB once so slider movement needs no subprocess.
        ppm = self.tk.call(str(original), "data", "-background", WELL, "-format", "PPM")
        self.pixels = ppm.split(b"\n", 3)[3]
        self.original_size = (original.width(), original.height())
        self.rendered_size = None
        self.update_feedback()
        self.queue_render()

    def set_percent(self, percent):
        self.percent = percent
        self.queue_render()

    def set_hover(self, hovering):
        self.hovering = hovering
        outline = ACCENT if hovering else "#344a5b"
        self.configure(background="#17372f" if hovering else WELL, highlightbackground=outline, highlightcolor=outline)
        self.update_feedback()

    def update_feedback(self):
        self.itemconfigure(self.bitmap, state="hidden" if self.hovering else "normal")
        self.itemconfigure(self.prompt, state="normal" if self.hovering or self.pixels is None else "hidden",
                           text="Release to open image" if self.hovering else "Drop an image here",
                           fill=ACCENT if self.hovering else MUTED)

    def queue_render(self, _=None):
        if self.pending is None:
            self.pending = self.after(16, self.render)

    def render(self):
        self.pending = None
        width, height = self.winfo_width(), self.winfo_height()
        for item in (self.bitmap, self.prompt):
            self.coords(item, width / 2, height / 2)
        if self.pixels is None or min(width, height) <= 24:
            return

        source_width, source_height = self.original_size
        fit = min(1, (width - 24) / source_width, (height - 24) / source_height)
        scale = fit * self.percent / IMAGE_MAX_PERCENT
        target_width = max(1, round(source_width * scale))
        target_height = max(1, round(source_height * scale))
        if self.rendered_size == (target_width, target_height):
            return

        offsets = [3 * (x * source_width // target_width) for x in range(target_width)]
        stride = 3 * source_width
        rows = []
        for y in range(target_height):
            row_start = (y * source_height // target_height) * stride
            row = self.pixels[row_start:row_start + stride]
            rows.append(b"".join(row[offset:offset + 3] for offset in offsets))
        ppm = f"P6\n{target_width} {target_height}\n255\n".encode("ascii") + b"".join(rows)
        photo = tk.PhotoImage(master=self, data=ppm, format="PPM")
        self.itemconfigure(self.bitmap, image=photo)
        self.photo = photo
        self.rendered_size = (target_width, target_height)


class CropWindow(tk.Toplevel):
    def __init__(self, tab, size, points=()):
        super().__init__(tab.app)
        self.tab = tab
        self.size = size
        self.source = tab.source
        self.photo = None
        self.points = list(points)
        self.drawing = False
        self.busy = False
        self.title("Crop Image")
        self.configure(background=SURFACE)
        self.transient(tab.app)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", self.close)

        width, height = size
        limit_width = max(240, min(900, self.winfo_screenwidth() - 120))
        limit_height = max(170, min(620, self.winfo_screenheight() - 210))
        fit = min(1, limit_width / width, limit_height / height)
        self.picture_width = max(1, round(width * fit))
        self.picture_height = max(1, round(height * fit))

        header = ttk.Frame(self, style="Card.TFrame", padding=(16, 12, 16, 9))
        header.pack(fill="x")
        ttk.Label(header, text="Lasso crop", style="Heading.TLabel").pack(side="left")
        ttk.Label(header, text=f"{width:,} × {height:,} px", style="Value.TLabel").pack(side="right")

        self.canvas = tk.Canvas(self, background=WELL, highlightthickness=0,
                                width=max(490, self.picture_width + 20), height=max(175, self.picture_height + 20))
        self.canvas.pack(fill="both", expand=True, padx=16)
        self.bitmap = self.canvas.create_image(0, 0, anchor="nw")
        self.canvas.bind("<Configure>", self.draw_selection)
        self.canvas.bind("<ButtonPress-1>", self.start_selection)
        self.canvas.bind("<B1-Motion>", self.extend_selection)
        self.canvas.bind("<ButtonRelease-1>", self.end_selection)

        footer = ttk.Frame(self, style="Card.TFrame", padding=(16, 9, 16, 12))
        footer.pack(fill="x")
        self.status = tk.StringVar(value="Opening crop preview…")
        ttk.Label(footer, textvariable=self.status, style="Hint.TLabel", wraplength=460).pack(anchor="w")
        buttons = ttk.Frame(footer, style="Card.TFrame")
        buttons.pack(fill="x", pady=(8, 0))
        self.cancel_button = ttk.Button(buttons, text="Cancel", command=self.close)
        self.cancel_button.pack(side="left")
        self.clear_button = ttk.Button(buttons, text="Clear Selection", command=self.clear_selection)
        self.clear_button.pack(side="left", padx=6)
        self.keep_button = ttk.Button(buttons, text="Keep Inside", style="Action.TButton", command=lambda: self.apply(True))
        self.keep_button.pack(side="right")
        self.remove_button = ttk.Button(buttons, text="Remove Inside", command=lambda: self.apply(False))
        self.remove_button.pack(side="right", padx=6)
        self.set_selection_ready(False)
        self.update_idletasks()
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())
        self.grab_set()

    def open_preview(self):
        def ready(data):
            if self.winfo_exists():
                self.photo = tk.PhotoImage(master=self, data=base64.b64encode(data), format="png")
                self.canvas.itemconfigure(self.bitmap, image=self.photo)
                self.canvas.configure(cursor="crosshair")
                self.set_selection_ready(bool(self.points))
                self.status.set("Redraw the lasso or clear the crop." if self.points else "Drag around the area you want to select.")
                self.draw_selection()

        def failed(error):
            if self.winfo_exists():
                self.status.set("Could not open the crop preview.")
                messagebox.showerror("Crop preview unavailable", str(error), parent=self)

        self.tab.submit(lambda: preview(self.source, self.picture_width, self.picture_height, exact=True), ready, failed)

    def image_position(self):
        return ((self.canvas.winfo_width() - self.picture_width) // 2,
                (self.canvas.winfo_height() - self.picture_height) // 2)

    def point_at(self, x, y):
        left, top = self.image_position()
        x = min(self.picture_width, max(0, x - left))
        y = min(self.picture_height, max(0, y - top))
        return x * self.size[0] / self.picture_width, y * self.size[1] / self.picture_height

    def start_selection(self, event):
        if self.photo is None or self.busy:
            return
        left, top = self.image_position()
        if not (left <= event.x <= left + self.picture_width and top <= event.y <= top + self.picture_height):
            return
        self.points = [self.point_at(event.x, event.y)]
        self.drawing = True
        self.set_selection_ready(False)
        self.status.set("Release to close the selection.")
        self.draw_selection()

    def extend_selection(self, event):
        if self.drawing:
            point = self.point_at(event.x, event.y)
            if point != self.points[-1]:
                self.points.append(point)
                self.draw_selection()

    def end_selection(self, event):
        if not self.drawing:
            return
        self.extend_selection(event)
        self.drawing = False
        valid = len(set(self.points)) >= 3
        self.set_selection_ready(valid)
        self.status.set("Keep the selection or cut a transparent hole." if valid else "Drag around the area you want to select.")
        self.draw_selection()

    def draw_selection(self, _=None):
        left, top = self.image_position()
        self.canvas.coords(self.bitmap, left, top)
        self.canvas.delete("lasso")
        if len(self.points) < 2:
            return
        coordinates = [(left + x * self.picture_width / self.size[0], top + y * self.picture_height / self.size[1])
                       for x, y in self.points]
        coordinates = [axis for point in coordinates for axis in point]
        if self.drawing or len(self.points) < 3:
            self.canvas.create_line(*coordinates, fill=ACCENT, width=2, tags="lasso")
        else:
            self.canvas.create_polygon(*coordinates, fill=ACCENT, stipple="gray25", outline=ACCENT, width=2, tags="lasso")

    def set_selection_ready(self, ready):
        state = ["!disabled"] if ready else ["disabled"]
        for button in (self.keep_button, self.remove_button):
            button.state(state)
        can_clear = not self.busy and (self.points or self.tab.cropped)
        self.clear_button.state(["!disabled"] if can_clear else ["disabled"])

    def clear_selection(self):
        self.points.clear()
        self.drawing = False
        if self.tab.cropped:
            self.tab.clear_crop()
            self.cancel_button.configure(text="Close")
            self.status.set("Crop cleared. Draw a new selection or close this window.")
        else:
            self.status.set("Drag around the area you want to select.")
        self.set_selection_ready(False)
        self.draw_selection()

    def apply(self, keep):
        points = tuple(self.points)
        self.busy = True
        self.cancel_button.state(["disabled"])
        self.set_selection_ready(False)
        self.status.set("Applying crop…")

        def succeeded(result):
            self.tab.apply_crop(result)
            self.busy = False
            self.close()

        def failed(error):
            self.busy = False
            self.cancel_button.state(["!disabled"])
            self.set_selection_ready(True)
            self.status.set("Could not apply crop.")
            messagebox.showerror("Crop failed", str(error), parent=self)

        self.tab.submit(lambda: crop_image(self.source, self.size, points, keep), succeeded, failed)

    def close(self, _=None):
        if not self.busy:
            self.tab.crop_dialog = None
            self.destroy()


class ImageTab(MediaTab):
    def __init__(self, parent, app):
        super().__init__(parent, app, "Image", [
            ("Images", "*.png *.jpg *.jpeg *.webp *.bmp *.tiff *.tif"), ("All files", "*"),
        ], "Export Image")
        self.original_image = None
        self.pre_crop_percent = None
        self.cropped = None
        self.crop_dialog = None
        self.status_after = None
        self.image_preview = ImagePreview(self)
        self.image_preview.grid(row=1, column=0, sticky="nsew")
        self.crop_button = ttk.Button(self.image_preview, text="Crop…", command=self.open_crop)
        self.crop_button.place(relx=1, x=-12, y=12, anchor="ne")
        self.crop_button.state(["disabled"])
        self.connect_drop(self.image_preview, self.image_preview.set_hover, (self.crop_button,))
        if not self.drop_target:
            self.image_preview.itemconfigure(self.image_preview.prompt, text="Open an image to preview it")
        saved_percent = app.settings.get("image_scale", 100)
        percent = saved_percent if isinstance(saved_percent, (int, float)) and 1 <= saved_percent <= IMAGE_MAX_PERCENT else 100
        self.percent = tk.DoubleVar(value=round(percent))
        self.dimensions = tk.StringVar(value="—")
        self.original = tk.StringVar()
        self.default_name = ""
        # Leave room on the source row for the lock control at the top right.
        self.source_name_limit = 44
        saved_lock = (app.settings.get("image_lock_width"), app.settings.get("image_lock_height"))
        self.locked_size = (
            (int(saved_lock[0]), int(saved_lock[1]))
            if all(isinstance(length, (int, float)) and not isinstance(length, bool) and 1 <= length <= 100_000
                   for length in saved_lock)
            else None
        )
        self.locked = bool(app.settings.get("image_lock_enabled")) and self.locked_size is not None
        self.lock_display = tk.StringVar(value="—")
        self.lock_hover = False
        lock_frame = tk.Frame(self.source_row, background=SURFACE)
        lock_frame.pack(side="right")
        self.lock_radio = tk.Canvas(lock_frame, width=26, height=26, background=SURFACE,
                                    highlightthickness=0, cursor="hand2", takefocus=True)
        self.lock_radio.pack(side="left")
        # Fixed-width labels: the radio and "Lock to" never move, however
        # many digits the resolution has; the number right-aligns in its slot.
        self.lock_toggle = tk.Label(lock_frame, text="Lock to", width=7, anchor="w", background=SURFACE,
                                    foreground=TEXT, font=("Segoe UI", 10), cursor="hand2")
        self.lock_toggle.pack(side="left", padx=(2, 0))
        self.lock_value = tk.Label(lock_frame, textvariable=self.lock_display, width=18, anchor="e",
                                   background=SURFACE, foreground=MUTED,
                                   font=("Consolas", 11, "bold"), cursor="hand2")
        self.lock_value.pack(side="left", padx=(4, 0))
        for widget in (self.lock_radio, self.lock_toggle, self.lock_value):
            widget.bind("<Button-1>", lambda _event: self.toggle_lock())
            widget.bind("<Enter>", lambda _event: self.set_lock_hover(True))
            widget.bind("<Leave>", lambda _event: self.set_lock_hover(False))
        self.lock_radio.bind("<space>", lambda _event: self.toggle_lock())
        self.lock_radio.bind("<Return>", lambda _event: self.toggle_lock())
        self.refresh_lock_control()

        controls = ttk.Frame(self, style="Card.TFrame")
        controls.grid(row=2, column=0, sticky="ew", pady=(13, 0))
        controls.grid_columnconfigure(0, weight=1)
        ttk.Label(controls, text="Resize", style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(controls, textvariable=self.dimensions, style="Value.TLabel").grid(row=0, column=1, sticky="e")
        self.slider = ttk.Scale(controls, from_=1, to=IMAGE_MAX_PERCENT, variable=self.percent, command=self.update_size)
        self.slider.grid(row=1, column=0, columnspan=2, sticky="ew", pady=7)
        self.slider.state(["disabled"])
        self.original_button = ttk.Button(controls, textvariable=self.original, style="OriginalSize.TButton",
                                          cursor="hand2", command=lambda: self.slider.set(100))
        self.original_button.grid(row=2, column=0, sticky="w")
        self.original_button.grid_remove()
        ttk.Label(controls, text=f"1% to {IMAGE_MAX_PERCENT}%", style="Hint.TLabel").grid(row=2, column=1, sticky="e")

    def inspect(self, source):
        return prepare_image(source)

    def set_lock_hover(self, hover):
        self.lock_hover = hover
        self.draw_lock_radio()

    def draw_lock_radio(self):
        canvas = self.lock_radio
        canvas.delete("all")
        centre = 13
        if self.locked:
            # Neon glow: soft rings around a bright ring and lit centre dot.
            for radius, colour in ((12, "#12362c"), (11, "#1a5242"), (10, "#278a6c")):
                canvas.create_oval(centre - radius, centre - radius, centre + radius, centre + radius,
                                   outline=colour, width=2)
            canvas.create_oval(centre - 9, centre - 9, centre + 9, centre + 9,
                               fill="#17352e", outline=ACCENT, width=2)
            canvas.create_oval(centre - 4, centre - 4, centre + 4, centre + 4,
                               fill=ACCENT, outline="#d9fff1", width=1)
            canvas.create_oval(centre - 2, centre - 2, centre + 2, centre + 2,
                               fill="#eafff6", outline="")
        elif self.lock_hover:
            canvas.create_oval(centre - 9, centre - 9, centre + 9, centre + 9,
                               fill="#22384a", outline="#c7d8e6", width=2)
            canvas.create_oval(centre - 2, centre - 2, centre + 2, centre + 2,
                               fill="#7d9bb3", outline="")
        else:
            canvas.create_oval(centre - 9, centre - 9, centre + 9, centre + 9,
                               fill="#1b2a39", outline="#7d93a8", width=2)
            canvas.create_oval(centre - 2, centre - 2, centre + 2, centre + 2,
                               fill="#42586c", outline="")

    def refresh_lock_control(self):
        self.draw_lock_radio()
        self.lock_toggle.configure(foreground=ACCENT if self.locked else TEXT)
        if self.locked and self.locked_size:
            width, height = self.locked_size
            self.lock_display.set(f"{width:,} × {height:,} px")
            self.lock_value.configure(foreground=ACCENT)
        elif self.info:
            width, height = scaled_size(self.info, round(self.percent.get()))
            self.lock_display.set(f"{width:,} × {height:,} px")
            self.lock_value.configure(foreground=MUTED)
        else:
            self.lock_display.set("—")
            self.lock_value.configure(foreground=MUTED)

    def show_temporary_status(self, text, delay_ms=4000):
        if self.status_after is not None:
            self.after_cancel(self.status_after)
        self.status.set(text)

        def clear_status():
            self.status_after = None
            if self.status.get() == text:
                self.status.set("")

        self.status_after = self.after(delay_ms, clear_status)

    def toggle_lock(self):
        if self.locked:
            self.locked = False
            if self.status_after is not None:
                self.after_cancel(self.status_after)
                self.status_after = None
            self.status.set("")
        else:
            candidate = scaled_size(self.info, round(self.percent.get())) if self.info else self.locked_size
            if candidate is None:
                self.show_temporary_status("Open an image first, then lock its resolution")
                return
            self.locked_size = candidate
            self.locked = True
            self.show_temporary_status("Resolution locked — press Save Settings to keep it")
        self.refresh_lock_control()

    def show_source(self, result):
        self.cropped = None
        self.pre_crop_percent = None
        self.original_image = result
        self.info, data = result
        self.original.set(f"Original {self.info.width:,} × {self.info.height:,} px")
        self.export_name.set("")
        if self.locked and self.locked_size:
            lock_width, lock_height = self.locked_size
            fit_percent = min(lock_width / self.info.width, lock_height / self.info.height) * 100
            self.percent.set(max(1, min(IMAGE_MAX_PERCENT, round(fit_percent))))
        self.show_working_image(data)

    @property
    def working_image(self):
        return self.cropped.path if self.cropped else self.source

    def can_load(self):
        return super().can_load() and self.crop_dialog is None

    def open_crop(self):
        if self.info and self.can_load():
            if self.cropped:
                self.crop_dialog = CropWindow(self, self.cropped.canvas_size, self.cropped.points)
            else:
                size = scaled_size(self.info, round(self.percent.get()))
                self.crop_dialog = CropWindow(self, size)
            self.crop_dialog.open_preview()

    def trim_export_extension(self):
        previous_extension = self.export_extension.get()
        name = self.export_name.get()
        if previous_extension and name.lower().endswith(previous_extension):
            self.export_name.set(name[:-len(previous_extension)])

    def apply_crop(self, result):
        self.trim_export_extension()
        if self.cropped is None:
            self.pre_crop_percent = round(self.percent.get())
            self.percent.set(100)
        self.cropped = result
        self.info = result.info
        self.show_working_image(result.thumbnail)
        self.status.set("Crop applied")

    def clear_crop(self):
        self.trim_export_extension()
        self.cropped = None
        self.info, thumbnail = self.original_image
        self.percent.set(self.pre_crop_percent)
        self.pre_crop_percent = None
        self.show_working_image(thumbnail)
        self.status.set("Crop cleared")

    def show_working_image(self, thumbnail):
        self.image_preview.set_image(thumbnail)
        self.export_extension.set(image_extension(self.working_image))
        self.crop_button.state(["!disabled"])
        self.slider.state(["!disabled"])
        self.original_button.grid()
        self.update_size()

    def update_size(self, _=None):
        if self.info:
            percent = round(self.percent.get())
            width, height = scaled_size(self.info, percent)
            pixels = width * height
            megapixels = f"{pixels / 1_000_000:,.6f}".rstrip("0").rstrip(".")
            self.dimensions.set(f"{width:,} × {height:,} px  ·  {megapixels} MP  ·  {percent}%")
            self.refresh_lock_control()
            self.image_preview.set_percent(percent)
            current_name = self.export_name.get()
            default_name = image_stem(self.source, width, height)
            if not current_name.strip() or current_name == self.default_name:
                self.export_name.set(default_name)
            self.default_name = default_name

    def export_task(self):
        source, folder = self.working_image, self.folder
        width, height = scaled_size(self.info, round(self.percent.get()))
        name = self.export_name.get().strip() or self.default_name
        return lambda: save_image(source, folder, width, height, name)


class VideoTab(MediaTab):
    def __init__(self, parent, app):
        super().__init__(parent, app, "Video", [
            ("Videos", "*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.wmv *.mpeg *.mpg"), ("All files", "*"),
        ], "Export Clip", ".mp4")
        self.start = tk.DoubleVar()
        self.end = tk.DoubleVar()
        self.clip_length = tk.StringVar(value="Open a video to set the trim range")
        self.values = {key: tk.StringVar(value="—") for key in ("start", "end")}
        self.sliders = {}
        self.frames = {}
        self.preview_after = None
        self.preview_version = 0
        self.preview_running = False
        self.player = None
        self.player_ready = False
        self.playing = False
        self.playback_ended = False
        self.playback_fallback = False
        self.play_after_fallback = False
        self.fallback_position = 0
        self.playback_temp = None
        self.playback_copy = None
        self.playback_poll = None
        self.seek_after = None
        self.seek_requested = None
        self.seek_in_progress = None
        self.playhead = tk.DoubleVar()
        self.playhead_label = tk.StringVar(value="00:00:00.000")

        previews = ttk.Frame(self, style="Card.TFrame")
        previews.grid(row=1, column=0, sticky="nsew")
        previews.grid_rowconfigure(0, weight=1)
        previews.grid_columnconfigure(0, weight=1)
        self.video_window = tk.Frame(previews, background=WELL, highlightthickness=2,
                                     highlightbackground="#344a5b", highlightcolor="#344a5b")
        self.video_window.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self.video_window.bind("<Configure>", self.repaint_video)
        self.video_window.bind("<Expose>", self.repaint_video)
        self.poster = self.preview_well(self.video_window, "Drop a video here")
        self.poster.place(relwidth=1, relheight=1)
        self.drop_hint = tk.Label(self.video_window, text="Release to open video", background="#17372f",
                                  foreground=ACCENT, font=("Segoe UI", 12), padx=18, pady=10)
        self.connect_drop(self.video_window, self.set_drop_hover, (self.poster, self.drop_hint))
        if not self.drop_target:
            self.poster.configure(text="Open a video to play it")

        frame_sidebar = ttk.Frame(previews, style="Card.TFrame")
        frame_sidebar.grid(row=0, column=1, sticky="ns")
        for key, title in (("start", "Start frame"), ("end", "End frame")):
            ttk.Label(frame_sidebar, text=title, style="Heading.TLabel").pack(anchor="w")
            well = tk.Frame(frame_sidebar, width=166, height=90, background=WELL)
            well.pack(pady=(3, 6))
            well.pack_propagate(False)
            self.frames[key] = self.preview_well(well, "—")
            self.frames[key].pack(fill="both", expand=True)

        controls = ttk.Frame(self, style="Card.TFrame")
        controls.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        controls.grid_columnconfigure(1, weight=1)
        self.play_button = ttk.Button(controls, text="Play", command=self.toggle_playback, width=8)
        self.play_button.grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.seek_slider = ttk.Scale(controls, from_=0, to=1, variable=self.playhead, command=self.queue_seek)
        self.seek_slider.grid(row=0, column=1, sticky="ew", padx=(5, 12), pady=(0, 6))
        ttk.Label(controls, textvariable=self.playhead_label, style="Value.TLabel", width=12).grid(row=0, column=2)
        self.mark_buttons = {}
        for row, (key, name, variable) in enumerate((("start", "Start", self.start), ("end", "End", self.end)), 1):
            ttk.Label(controls, text=name, style="Heading.TLabel", width=6).grid(row=row, column=0, sticky="w")
            slider = ttk.Scale(controls, from_=0, to=1, variable=variable,
                               command=lambda value, point=key: self.update_range(point))
            slider.grid(row=row, column=1, sticky="ew", padx=(5, 12), pady=7)
            slider.state(["disabled"])
            self.sliders[key] = slider
            ttk.Label(controls, textvariable=self.values[key], style="Value.TLabel", width=12).grid(row=row, column=2)
            mark = ttk.Button(controls, text=f"Set {name}", command=lambda point=key: self.set_trim_from_playhead(point), width=9)
            mark.grid(row=row, column=3, padx=(5, 0), sticky="e")
            self.mark_buttons[key] = mark
        ttk.Label(controls, textvariable=self.clip_length, style="Hint.TLabel").grid(row=3, column=0, columnspan=4, sticky="w")
        self.set_playback_ready(False)

    def inspect(self, source):
        info = probe(source, video=True)
        try:
            poster = preview(source, 530, 286, position=0)
        except (OSError, RuntimeError, ValueError):
            poster = None
        return info, poster

    def set_drop_hover(self, hovering):
        outline = ACCENT if hovering else "#344a5b"
        self.video_window.configure(highlightbackground=outline, highlightcolor=outline)
        if hovering:
            self.drop_hint.place(relx=0.5, rely=0.5, anchor="center")
            self.drop_hint.lift()
        else:
            self.drop_hint.place_forget()

    def show_source(self, result):
        info, poster = result
        self.close_playback()
        self.info = info
        self.export_name.set(clip_stem(self.source))
        start, end = 0, info.duration
        saved = self.app.saved_trim
        if isinstance(saved, dict) and os.path.normcase(str(saved.get("source"))) == os.path.normcase(str(self.source)):
            first, last = saved.get("start"), saved.get("end")
            if all(isinstance(value, (int, float)) and math.isfinite(value) for value in (first, last)):
                if 0 <= first < last <= info.duration:
                    start, end = first, last
        for slider in self.sliders.values():
            slider.configure(to=info.duration)
            slider.state(["!disabled"])
        self.start.set(start)
        self.end.set(end)
        for label in self.frames.values():
            label.configure(image="", text="Loading frame…")
            label.photo = None
        self.update_range("start")
        self.seek_slider.configure(to=info.duration)
        self.display_position(0)
        self.poster.configure(image="", text="Opening video…")
        self.poster.photo = None
        self.poster.place(relwidth=1, relheight=1)
        if poster:
            self.show_png(self.poster, poster)
        self.playback_fallback = False
        self.play_after_fallback = False
        self.fallback_position = 0
        self.open_player(self.source)

    def set_playback_ready(self, ready):
        self.player_ready = ready
        state = ["!disabled"] if ready else ["disabled"]
        for widget in (self.play_button, self.seek_slider, *self.mark_buttons.values()):
            widget.state(state)

    def open_player(self, source):
        try:
            self.player = WindowsPlayer(self.video_window.winfo_id(), source)
        except OSError:
            self.playback_failed()
        else:
            self.schedule_playback_poll()

    def schedule_playback_poll(self):
        if self.playback_poll is None and (self.player or self.playback_copy):
            self.playback_poll = self.after(70, self.poll_playback)

    def close_playback(self):
        if self.playback_poll is not None:
            self.after_cancel(self.playback_poll)
            self.playback_poll = None
        if self.player:
            self.player.close()
            self.player = None
        if self.playback_copy:
            if self.playback_copy.poll() is None:
                self.playback_copy.kill()
                self.playback_copy.wait()
            self.playback_copy = None
        if self.playback_temp:
            self.playback_temp.cleanup()
            self.playback_temp = None
        if self.seek_after is not None:
            self.after_cancel(self.seek_after)
            self.seek_after = None
        self.seek_requested = self.seek_in_progress = None
        self.playing = self.playback_ended = False
        self.play_button.configure(text="Play")
        self.set_playback_ready(False)

    def playback_failed(self, *, retry_play=False):
        resume = self.playing or retry_play
        position = self.playhead.get()
        self.close_playback()
        self.poster.place(relwidth=1, relheight=1)
        self.poster.configure(image="")
        self.poster.photo = None
        if not self.playback_fallback:
            self.playback_fallback = True
            self.play_after_fallback = resume
            self.fallback_position = position
            self.poster.configure(text="Preparing video for playback…")
            try:
                self.playback_temp = tempfile.TemporaryDirectory(prefix="media-tools-playback-")
                self.playback_copy = start_playback_copy(self.source, Path(self.playback_temp.name) / "playback.mp4")
                self.schedule_playback_poll()
                return
            except (OSError, RuntimeError):
                self.close_playback()
        self.poster.configure(text="Playback unavailable for this file")

    def repaint_video(self, _=None):
        if self.player_ready:
            self.player.repaint()

    def toggle_playback(self):
        try:
            if self.playing:
                self.player.pause()
            else:
                if self.playback_ended:
                    self.display_position(0)
                    self.player.seek(0)
                    self.playback_ended = False
                self.player.play()
        except OSError:
            self.playback_failed(retry_play=not self.playing)
            return
        self.playing = not self.playing
        self.play_button.configure(text="Pause" if self.playing else "Play")

    def display_position(self, position):
        position = min(max(position, 0), self.info.duration)
        self.playhead.set(position)
        self.playhead_label.set(timecode(position))

    def queue_seek(self, value):
        self.seek_requested = float(value)
        self.display_position(self.seek_requested)
        if self.seek_after is not None:
            self.after_cancel(self.seek_after)
        self.seek_after = self.after(90, self.apply_seek)

    def apply_seek(self):
        self.seek_after = None
        if self.seek_in_progress is None and self.seek_requested is not None:
            position = self.seek_requested
            self.seek_requested = None
            try:
                self.player.seek(position)
            except OSError:
                self.status.set("Could not seek to that point")
            else:
                self.seek_in_progress = position
                self.playback_ended = False

    def poll_playback(self):
        self.playback_poll = None
        if self.playback_copy and self.playback_copy.poll() is not None:
            finished = self.playback_copy
            self.playback_copy = None
            if finished.returncode == 0:
                self.open_player(Path(self.playback_temp.name) / "playback.mp4")
            else:
                self.playback_failed()
        while self.player and self.player.events:
            kind, result = self.player.events.popleft()
            if kind == POSITION_SET:
                target = self.seek_in_progress
                self.seek_in_progress = None
                if self.seek_after is None:
                    self.apply_seek()
                if result < 0:
                    self.status.set("Could not seek to that point")
                elif target is not None and self.seek_requested is None and self.seek_in_progress is None and not self.playing:
                    self.show_seek_frame(target)
            elif result < 0 or kind == ERROR:
                self.playback_failed()
            elif kind == MEDIA_ITEM_SET:
                self.set_playback_ready(True)
                if not self.poster.cget("image"):
                    self.poster.configure(text="Press Play")
                if self.fallback_position:
                    self.seek_requested = self.fallback_position
                    self.display_position(self.fallback_position)
                    self.fallback_position = 0
                    self.apply_seek()
                if self.play_after_fallback:
                    self.play_after_fallback = False
                    self.toggle_playback()
            elif kind == PLAY:
                if not self.player.has_video_output():
                    self.playback_failed(retry_play=True)
                    continue
                self.playing = True
                self.play_button.configure(text="Pause")
                self.poster.place_forget()
                self.repaint_video()
            elif kind in (PAUSE, STOP, PLAYBACK_ENDED):
                self.playing = False
                self.play_button.configure(text="Play")
                if kind == PLAYBACK_ENDED:
                    self.playback_ended = True
                    self.display_position(self.info.duration)
        if self.player_ready and not self.playback_ended and self.seek_requested is None and self.seek_in_progress is None:
            position = self.player.position()
            if position is not None:
                self.display_position(position)
        self.schedule_playback_poll()

    def show_seek_frame(self, position):
        player, source = self.player, self.source
        frame_time = max(0, min(position, self.info.duration - self.info.frame_time))

        def show(data):
            if player is self.player and not self.playing and abs(self.playhead.get() - position) < 0.1:
                self.show_png(self.poster, data)
                self.poster.place(relwidth=1, relheight=1)

        self.submit(lambda: preview(source, 530, 286, position=frame_time), show, lambda error: None)

    def set_trim_from_playhead(self, point):
        position = self.playhead.get()
        if self.seek_requested is None and self.seek_in_progress is None and not self.playback_ended:
            current = self.player.position()
            if current is not None:
                position = min(current, self.info.duration)
        minimum = min(self.info.frame_time, self.info.duration)
        if point == "start" and position > self.end.get() - minimum + 0.000001:
            self.status.set("Choose a start point before the end.")
            return
        if point == "end" and position < self.start.get() + minimum - 0.000001:
            self.status.set("Choose an end point after the start.")
            return
        (self.start if point == "start" else self.end).set(position)
        self.update_range(point)
        self.status.set(f"{point.capitalize()} set to {timecode(position)}")

    def update_range(self, changed):
        minimum = min(self.info.frame_time, self.info.duration)
        start, end = self.start.get(), self.end.get()
        if changed == "start":
            start = min(start, max(0, end - minimum))
            self.start.set(start)
        else:
            end = max(end, min(self.info.duration, start + minimum))
            self.end.set(end)
        self.values["start"].set(timecode(start))
        self.values["end"].set(timecode(end))
        self.clip_length.set(f"Clip length {timecode(end - start)}  ·  Source {timecode(self.info.duration)}")
        self.preview_version += 1
        if self.preview_after is not None:
            self.after_cancel(self.preview_after)
        self.preview_after = self.after(160, self.update_previews)

    def update_previews(self):
        self.preview_after = None
        if self.preview_running:
            return
        self.preview_running = True
        source, version = self.source, self.preview_version
        start = self.start.get()
        end = max(start, self.end.get() - self.info.frame_time)

        def load():
            pictures = {}
            for point, timestamp in (("start", start), ("end", end)):
                try:
                    pictures[point] = preview(source, 166, 90, position=timestamp)
                except (OSError, RuntimeError, ValueError):
                    pictures[point] = None
            return pictures

        def display(pictures):
            self.preview_running = False
            if version != self.preview_version:
                if self.preview_after is None:
                    self.update_previews()
                return
            for point, label in self.frames.items():
                if pictures.get(point):
                    self.show_png(label, pictures[point])
                else:
                    label.configure(image="", text="Preview unavailable")
                    label.photo = None

        self.submit(load, display, lambda error: display({}))

    def export_task(self):
        source, folder = self.source, self.folder
        start, end = self.start.get(), self.end.get()
        name = self.export_name.get()
        return lambda: save_clip(source, folder, start, end, name)


if __name__ == "__main__":
    MediaTools().mainloop()
