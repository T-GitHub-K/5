from io import BytesIO
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageGrab, ImageTk

Rect = tuple[int, int, int, int]
MIN_SELECTION_SIZE = 24
HANDLE_RADIUS = 8


def _resize_rect(
    rect: Rect,
    handle: str,
    x: int,
    y: int,
    bounds: tuple[int, int],
    min_size: int = MIN_SELECTION_SIZE,
) -> Rect:
    left, top, right, bottom = rect
    width, height = bounds
    x = min(max(x, 0), width)
    y = min(max(y, 0), height)

    if "w" in handle:
        left = min(x, right - min_size)
    if "e" in handle:
        right = max(x, left + min_size)
    if "n" in handle:
        top = min(y, bottom - min_size)
    if "s" in handle:
        bottom = max(y, top + min_size)

    return (
        max(0, left),
        max(0, top),
        min(width, right),
        min(height, bottom),
    )


def _move_rect(rect: Rect, dx: int, dy: int, bounds: tuple[int, int]) -> Rect:
    left, top, right, bottom = rect
    width, height = bounds
    dx = min(max(dx, -left), width - right)
    dy = min(max(dy, -top), height - bottom)
    return left + dx, top + dy, right + dx, bottom + dy


def _crop_image(image: Image.Image, rect: Rect, view_size: tuple[int, int]) -> Image.Image:
    left, top, right, bottom = rect
    view_width, view_height = view_size
    scale_x = image.width / view_width
    scale_y = image.height / view_height
    source_rect = (
        round(left * scale_x),
        round(top * scale_y),
        round(right * scale_x),
        round(bottom * scale_y),
    )
    return image.crop(source_rect)


class _RegionSelector:
    def __init__(self, screenshot: Image.Image) -> None:
        self.screenshot = screenshot
        self.result: bytes | None = None
        self.rect: Rect | None = None
        self.drag_mode: str | None = None
        self.drag_handle: str | None = None
        self.drag_start = (0, 0)
        self.drag_origin: Rect | None = None
        self.toolbar: ttk.Frame | None = None

        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.view_width = self.root.winfo_screenwidth()
        self.view_height = self.root.winfo_screenheight()
        self.root.geometry(f"{self.view_width}x{self.view_height}+0+0")

        display_image = screenshot
        if screenshot.size != (self.view_width, self.view_height):
            display_image = screenshot.resize((self.view_width, self.view_height), Image.Resampling.LANCZOS)
        self.photo = ImageTk.PhotoImage(display_image)

        self.canvas = tk.Canvas(
            self.root,
            width=self.view_width,
            height=self.view_height,
            highlightthickness=0,
            cursor="crosshair",
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.create_image(0, 0, anchor="nw", image=self.photo)
        self.guide_background = self.canvas.create_rectangle(
            10,
            10,
            min(self.view_width - 10, 940),
            72,
            fill="#14243a",
            outline="#ffffff",
            width=1,
            tags="guide",
        )
        self.guide_text = self.canvas.create_text(
            22,
            19,
            anchor="nw",
            width=min(self.view_width - 44, 900),
            text="表示中の地図上をドラッグして範囲を選択します。枠内を移動、丸いハンドルでサイズ調整し、終点付近の「コピー」「キャンセル」を選択できます。Escでキャンセル。",
            fill="#ffffff",
            font=("Meiryo UI", 11),
            tags="guide",
        )

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.root.bind("<Escape>", lambda event: event.widget.quit())
        self.root.protocol("WM_DELETE_WINDOW", self._cancel)
        self.root.focus_force()

    def run(self) -> bytes | None:
        try:
            self.root.mainloop()
        finally:
            self.root.destroy()
        return self.result

    def _cancel(self) -> None:
        self.root.quit()

    def _accept(self) -> None:
        if self.rect is None:
            return
        cropped = _crop_image(
            self.screenshot,
            self.rect,
            (self.view_width, self.view_height),
        )
        buffer = BytesIO()
        cropped.save(buffer, format="PNG")
        self.result = buffer.getvalue()
        self.root.quit()

    def _handle_centers(self, rect: Rect) -> dict[str, tuple[int, int]]:
        left, top, right, bottom = rect
        middle_x = (left + right) // 2
        middle_y = (top + bottom) // 2
        return {
            "nw": (left, top),
            "n": (middle_x, top),
            "ne": (right, top),
            "e": (right, middle_y),
            "se": (right, bottom),
            "s": (middle_x, bottom),
            "sw": (left, bottom),
            "w": (left, middle_y),
        }

    def _hit_test(self, x: int, y: int) -> tuple[str | None, bool]:
        if self.rect is None:
            return None, False
        for handle, (center_x, center_y) in self._handle_centers(self.rect).items():
            if max(abs(x - center_x), abs(y - center_y)) <= HANDLE_RADIUS + 2:
                return handle, True
        left, top, right, bottom = self.rect
        return None, left <= x <= right and top <= y <= bottom

    def _on_press(self, event: tk.Event) -> None:
        self._hide_toolbar()
        handle, inside = self._hit_test(event.x, event.y)
        self.drag_start = (event.x, event.y)
        self.drag_origin = self.rect
        if handle:
            self.drag_mode = "resize"
            self.drag_handle = handle
        elif inside:
            self.drag_mode = "move"
            self.drag_handle = None
        else:
            self.rect = (event.x, event.y, event.x, event.y)
            self.drag_mode = "select"
            self.drag_handle = None
        self._draw_selection()

    def _on_drag(self, event: tk.Event) -> None:
        x = min(max(event.x, 0), self.view_width)
        y = min(max(event.y, 0), self.view_height)
        if self.drag_mode == "select":
            start_x, start_y = self.drag_start
            self.rect = (
                min(start_x, x),
                min(start_y, y),
                max(start_x, x),
                max(start_y, y),
            )
        elif self.drag_mode == "move" and self.drag_origin is not None:
            start_x, start_y = self.drag_start
            self.rect = _move_rect(
                self.drag_origin,
                x - start_x,
                y - start_y,
                (self.view_width, self.view_height),
            )
        elif (
            self.drag_mode == "resize"
            and self.drag_origin is not None
            and self.drag_handle is not None
        ):
            self.rect = _resize_rect(
                self.drag_origin,
                self.drag_handle,
                x,
                y,
                (self.view_width, self.view_height),
            )
        self._draw_selection()

    def _on_release(self, event: tk.Event) -> None:
        if self.drag_mode is None:
            return
        self.drag_mode = None
        self.drag_handle = None
        if self.rect is None:
            return
        left, top, right, bottom = self.rect
        if right - left < MIN_SELECTION_SIZE or bottom - top < MIN_SELECTION_SIZE:
            self.rect = None
            self._draw_selection()
            self._set_guide("範囲が小さすぎます。もう一度ドラッグして選択してください。")
            return
        self._draw_selection()
        self._set_guide(
            f"枠内をドラッグして移動、丸いハンドルでサイズ調整できます。範囲: {right - left} × {bottom - top} px"
        )
        x = min(max(event.x, 0), self.view_width)
        y = min(max(event.y, 0), self.view_height)
        self._show_toolbar(x, y)

    def _set_guide(self, text: str) -> None:
        self.canvas.itemconfigure(self.guide_text, text=text)
        bounds = self.canvas.bbox(self.guide_text)
        if bounds:
            self.canvas.coords(
                self.guide_background,
                10,
                10,
                min(self.view_width - 10, bounds[2] + 14),
                max(48, bounds[3] + 12),
            )

    def _draw_selection(self) -> None:
        self.canvas.delete("selection")
        if self.rect is None:
            return
        left, top, right, bottom = self.rect
        if right <= left or bottom <= top:
            return

        mask = {"fill": "#000000", "stipple": "gray50", "outline": "", "tags": "selection"}
        self.canvas.create_rectangle(0, 0, self.view_width, top, **mask)
        self.canvas.create_rectangle(0, bottom, self.view_width, self.view_height, **mask)
        self.canvas.create_rectangle(0, top, left, bottom, **mask)
        self.canvas.create_rectangle(right, top, self.view_width, bottom, **mask)
        self.canvas.create_rectangle(
            left,
            top,
            right,
            bottom,
            outline="#30a5ff",
            width=2,
            tags="selection",
        )

        for center_x, center_y in self._handle_centers(self.rect).values():
            self.canvas.create_oval(
                center_x - HANDLE_RADIUS,
                center_y - HANDLE_RADIUS,
                center_x + HANDLE_RADIUS,
                center_y + HANDLE_RADIUS,
                fill="#ffffff",
                outline="#0878d1",
                width=2,
                tags="selection",
            )
        self.canvas.tag_raise("guide")

    def _show_toolbar(self, x: int, y: int) -> None:
        self._hide_toolbar()
        self.toolbar = ttk.Frame(self.canvas, padding=4)
        ttk.Button(self.toolbar, text="コピー", command=self._accept).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(self.toolbar, text="キャンセル", command=self._cancel).pack(side=tk.LEFT)
        self.toolbar.update_idletasks()
        toolbar_width = self.toolbar.winfo_reqwidth()
        toolbar_height = self.toolbar.winfo_reqheight()
        left = x + 12
        top = y + 12
        if left + toolbar_width > self.view_width:
            left = x - toolbar_width - 12
        if top + toolbar_height > self.view_height:
            top = y - toolbar_height - 12
        left = min(max(left, 0), self.view_width - toolbar_width)
        top = min(max(top, 0), self.view_height - toolbar_height)
        self.canvas.create_window(
            left,
            top,
            anchor="nw",
            window=self.toolbar,
            tags="toolbar",
        )

    def _hide_toolbar(self) -> None:
        if self.toolbar is not None:
            self.canvas.delete("toolbar")
            self.toolbar.destroy()
            self.toolbar = None


def select_screen_region() -> bytes | None:
    screenshot = ImageGrab.grab()
    return _RegionSelector(screenshot).run()
