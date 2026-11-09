"""The overlay: watch part of the screen, OCR Japanese, show the translation.

A worker thread grabs the region every ``interval`` seconds. When the picture
changes it waits for it to settle (text still typing out), runs OCR, translates
through the same pipeline and translation memory as file mode, and hands the
result to a click-through, always-on-top window.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (QAction, QColor, QFont, QFontMetrics, QGuiApplication, QIcon,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

from ..config import data_dir
from ..translators import BackendError, Translator
from .capture import (Grabber, Rect, difference, exclude_from_capture, find_window,
                      make_dpi_aware, thumbnail, window_client_rect)
from .ocr import Block, OcrError, group_lines, has_jp, make_ocr

STATE_FILE = "overlay.json"


def _load_saved() -> dict:
    p = data_dir() / STATE_FILE
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(state: dict) -> None:
    p = data_dir() / STATE_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=1), encoding="utf-8")


def _dpr() -> float:
    scr = QGuiApplication.primaryScreen()
    return scr.devicePixelRatio() if scr else 1.0


# --------------------------------------------------------------------------
# Region selection


class RegionSelector(QWidget):
    """Full-screen dim layer; drag a rectangle, Esc to cancel."""

    def __init__(self, hint: str):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.CrossCursor)
        geo = QRect()
        for s in QGuiApplication.screens():
            geo = geo.united(s.geometry())
        self.setGeometry(geo)
        self.hint = hint
        self.start: QPoint | None = None
        self.end: QPoint | None = None
        self.result: QRect | None = None
        self.loop_done = False

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 110))
        p.setPen(QColor(255, 255, 255))
        f = QFont()
        f.setPointSize(16)
        p.setFont(f)
        p.drawText(self.rect().adjusted(0, 40, 0, 0), Qt.AlignHCenter | Qt.AlignTop, self.hint)
        if self.start and self.end:
            r = QRect(self.start, self.end).normalized()
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(r, Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setPen(QPen(QColor(80, 200, 255), 2))
            p.drawRect(r)

    def mousePressEvent(self, e):
        self.start = self.end = e.position().toPoint()
        self.update()

    def mouseMoveEvent(self, e):
        if self.start:
            self.end = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, e):
        if self.start:
            r = QRect(self.start, e.position().toPoint()).normalized()
            if r.width() > 10 and r.height() > 10:
                self.result = r.translated(self.geometry().topLeft())
        self.loop_done = True
        self.close()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.loop_done = True
            self.close()


def select_region(app: QApplication, hint: str) -> Rect | None:
    sel = RegionSelector(hint)
    sel.show()
    sel.activateWindow()
    while not sel.loop_done:
        app.processEvents()
        time.sleep(0.01)
    if not sel.result:
        return None
    d = _dpr()
    r = sel.result
    return Rect(int(r.x() * d), int(r.y() * d), int(r.width() * d), int(r.height() * d))


# --------------------------------------------------------------------------
# Worker


@dataclass
class Shown:
    """What the overlay draws. Coordinates are screen pixels (physical)."""
    region: Rect | None = None
    blocks: list = field(default_factory=list)  # [(Block, translation)]
    status: str = ""


class Worker(QObject):
    result = Signal(object)
    hide_for_capture = Signal()
    show_after_capture = Signal()

    def __init__(self, tr: Translator, cfg: dict, region: Rect | None, window: str | None,
                 mode: str):
        super().__init__()
        self.tr = tr
        self.cfg = cfg
        self.region = region
        self.window_title = window
        self.mode = mode
        self.interval = float(cfg.get("interval", 1.0))
        self.paused = False
        self.force = False
        self.stop = False
        self.last_text = ""
        self.last_original = ""
        self.needs_hide = False

    def screen_rect(self) -> Rect | None:
        if self.window_title:
            hwnd = find_window(self.window_title)
            win = window_client_rect(hwnd)
            if win is None:
                return None
            if self.region is None:
                return win
            return self.region.offset(win.x, win.y)
        return self.region

    def run(self):
        try:
            ocr = make_ocr(self.cfg.get("ocr", "auto"))
        except OcrError as e:
            self.result.emit(Shown(None, [], f"OCR unavailable: {e}"))
            return
        if self.mode == "full" and not ocr.gives_positions:
            self.mode = "box"
        grabber = Grabber()
        prev = None
        pending = True
        changed_at = 0.0
        self.result.emit(Shown(self.screen_rect(), [], f"watching ({ocr.name} OCR)"))
        while not self.stop:
            time.sleep(self.interval)
            if self.paused:
                continue
            rect = self.screen_rect()
            if rect is None:
                self.result.emit(Shown(None, [], "game window not found"))
                continue
            if self.needs_hide:
                self.hide_for_capture.emit()
                time.sleep(0.05)
            img = grabber.grab(rect)
            if self.needs_hide:
                self.show_after_capture.emit()
            th = thumbnail(img)
            diff = difference(prev, th)
            prev = th
            if diff > 1.5:
                pending = True
                changed_at = time.time()
                continue  # wait until the text stops typing out
            if not (pending or self.force) or time.time() - changed_at < self.interval * 0.9:
                continue
            pending = False
            self.force = False
            try:
                self.process(img, rect, ocr)
            except BackendError as e:
                self.result.emit(Shown(rect, [], f"translation failed: {e}"))
            except Exception as e:  # keep the overlay alive
                self.result.emit(Shown(rect, [], f"error: {e}"))

    def process(self, img, rect: Rect, ocr):
        lines = [l for l in ocr.read(img) if has_jp(l.text)]
        if self.mode == "box" or not ocr.gives_positions:
            text = "\n".join(l.text for l in sorted(lines, key=lambda l: (l.y, l.x)))
            if not text:
                return
            if text == self.last_text:
                return
            self.last_text = text
            tl = self.tr.translate(text, "dialogue")
            self.last_original = text
            self.result.emit(Shown(rect, [(Block(text, 0, 0, rect.w, rect.h), tl)], ""))
        else:
            blocks = group_lines(lines)
            key = "\n\n".join(b.text for b in blocks)
            if key == self.last_text:
                return
            self.last_text = key
            self.last_original = key
            res = self.tr.translate_many([(b.text, "dialogue") for b in blocks])
            self.result.emit(Shown(rect, [(b, res.get(b.text, b.text)) for b in blocks], ""))


# --------------------------------------------------------------------------
# Overlay window


class Overlay(QWidget):
    def __init__(self, cfg: dict, position: str, mode: str):
        flags = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                 | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("rpgtl overlay")
        self.cfg = cfg
        self.position = position
        self.mode = mode
        self.shown = Shown()
        self.font_ = QFont(cfg.get("font", "Segoe UI" if sys.platform == "win32" else "Sans Serif"))
        self.font_.setPointSize(int(cfg.get("font_size", 18)))
        self.alpha = int(255 * float(cfg.get("opacity", 0.85)))
        self.show_original = bool(cfg.get("show_original", False))
        self.excluded = False
        self.on_exclude_failed = None

    def update_shown(self, s: Shown):
        if s.region is None and not s.status:
            return
        if s.region is None:
            self.shown.status = s.status
        else:
            if s.blocks or not self.shown.blocks:
                self.shown = s
            else:
                self.shown.status = s.status
                self.shown.region = s.region
        self.relayout()

    def relayout(self):
        r = self.shown.region
        if r is None:
            return
        d = _dpr()
        x, y, w, h = r.x / d, r.y / d, r.w / d, r.h / d
        if self.mode == "box":
            if self.position == "below":
                y += h
            elif self.position == "above":
                y -= h
        self.setGeometry(int(x), int(y), max(int(w), 200), max(int(h), 60))
        if not self.isVisible():
            self.show()
            if sys.platform == "win32" and not self.excluded:
                self.excluded = exclude_from_capture(int(self.winId()))
                if not self.excluded and self.on_exclude_failed:
                    # Older Windows: hide the overlay for each capture instead.
                    self.on_exclude_failed()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(self.font_)
        bg = QColor(12, 14, 22, self.alpha)
        fg = QColor(245, 245, 245)
        d = _dpr()
        if not self.shown.blocks:
            if self.shown.status:
                self._panel(p, QRect(0, 0, self.width(), 34), "rpgtl: " + self.shown.status,
                            bg, QColor(180, 200, 220), small=True)
            return
        for block, text in self.shown.blocks:
            if self.show_original:
                text = block.text + "\n\n" + text
            if self.mode == "box":
                rect = QRect(0, 0, self.width(), self.height())
            else:
                rect = QRect(int(block.x / d), int(block.y / d),
                             max(int(block.w / d), 160), max(int(block.h / d), 24))
            self._panel(p, rect, text, bg, fg)

    def _panel(self, p: QPainter, rect: QRect, text: str, bg, fg, small=False):
        font = QFont(self.font_)
        if small:
            font.setPointSize(max(9, font.pointSize() - 6))
        # Shrink the font until the text fits the panel.
        flags = Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop
        inner = rect.adjusted(10, 8, -10, -8)
        while font.pointSize() > 8:
            br = QFontMetrics(font).boundingRect(inner, flags, text)
            if br.height() <= inner.height():
                break
            font.setPointSize(font.pointSize() - 1)
        path = QPainterPath()
        path.addRoundedRect(rect.adjusted(1, 1, -1, -1), 8, 8)
        p.fillPath(path, bg)
        p.setFont(font)
        p.setPen(fg)
        p.drawText(inner, flags, text)


def _icon() -> QIcon:
    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(40, 120, 220))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(2, 2, 28, 28, 6, 6)
    p.setPen(QColor(255, 255, 255))
    f = QFont()
    f.setBold(True)
    f.setPointSize(12)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, "訳")
    p.end()
    return QIcon(pm)


def run_overlay(tr: Translator, cfg: dict, region: str | None = None, window: str | None = None,
                mode: str = "box", position: str | None = None, select: bool = False) -> int:
    if window and sys.platform != "win32":
        print("--window works on Windows only; use --select or --region instead.", file=sys.stderr)
        return 2
    make_dpi_aware()
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    saved = _load_saved()
    position = position or ("over" if sys.platform == "win32" else "below")

    key = f"window:{window}" if window else "screen"
    rect: Rect | None = None
    if region:
        rect = Rect.parse(region)
    elif not select and saved.get(key):
        rect = Rect.parse(saved[key])
    if rect is None and not (window and mode == "full" and not select):
        hint = ("Drag a box around the game's text window (Esc to cancel)" if mode == "box"
                else "Drag a box around the part of the game to translate (Esc to cancel)")
        rect = select_region(app, hint)
        if rect is None:
            print("No region selected.", file=sys.stderr)
            return 1
        if window:
            win = window_client_rect(find_window(window))
            if win is None:
                print(f"No window with '{window}' in its title.", file=sys.stderr)
                return 1
            rect = Rect(rect.x - win.x, rect.y - win.y, rect.w, rect.h)
    if rect is not None:
        saved[key] = str(rect)
        _save(saved)
        print(f"Region {rect} (x,y,width,height){' relative to the window' if window else ''}.")
        print(f"Reuse it next time automatically, or pass --region {rect}.")

    overlay = Overlay(cfg, position, mode)
    worker = Worker(tr, cfg, rect, window, mode)
    # Off Windows the overlay cannot be hidden from screenshots: when it sits on
    # top of the text it is hidden for the moment of each capture.
    covers_text = mode == "full" or position == "over"
    worker.needs_hide = sys.platform != "win32" and covers_text
    if covers_text:
        overlay.on_exclude_failed = lambda: setattr(worker, "needs_hide", True)
    thread = QThread()
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.result.connect(overlay.update_shown)
    worker.hide_for_capture.connect(overlay.hide, Qt.BlockingQueuedConnection)
    worker.show_after_capture.connect(overlay.show, Qt.BlockingQueuedConnection)

    def quit_all():
        worker.stop = True
        thread.quit()
        thread.wait(3000)
        app.quit()

    menu = QMenu()
    act_pause = QAction("Pause", menu, checkable=True)
    act_pause.toggled.connect(lambda v: setattr(worker, "paused", v))
    act_hide = QAction("Hide overlay", menu, checkable=True)
    act_hide.toggled.connect(lambda v: overlay.setVisible(not v))
    act_orig = QAction("Show Japanese too", menu, checkable=True)
    act_orig.setChecked(overlay.show_original)

    def toggle_orig(v):
        overlay.show_original = v
        overlay.update()
    act_orig.toggled.connect(toggle_orig)

    def refresh():
        worker.last_text = ""
        worker.force = True
    act_refresh = QAction("Translate again now", menu)
    act_refresh.triggered.connect(refresh)

    def copy_original():
        QGuiApplication.clipboard().setText(worker.last_original)
    act_copy = QAction("Copy Japanese text", menu)
    act_copy.triggered.connect(copy_original)
    act_quit = QAction("Quit", menu)
    act_quit.triggered.connect(quit_all)
    for a in (act_refresh, act_pause, act_hide, act_orig, act_copy):
        menu.addAction(a)
    menu.addSeparator()
    menu.addAction(act_quit)
    tray = None
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(_icon())
        tray.setToolTip("rpgtl overlay")
        tray.setContextMenu(menu)
        tray.show()
        print("Use the tray icon (訳) to pause, re-translate or quit.")
    print("Press Ctrl+C here to stop.")

    # Let Ctrl+C in the terminal reach Python.
    import signal
    signal.signal(signal.SIGINT, lambda *_: quit_all())
    tick = QTimer()
    tick.start(250)
    tick.timeout.connect(lambda: None)

    thread.start()
    return app.exec()
