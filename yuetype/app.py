"""粤提示 — floating helper: translate what you type into Cantonese (with Jyutping), French or German."""
import sys
import threading

import ToJyutping
from AppKit import NSApplication
from PyQt6.QtCore import QObject, QPoint, QRect, QRectF, QSettings, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import macos
from .translate import ENGINE_NAMES, LANGS, current_engine, translate

MAX_CHARS = 500
WIDTH = 320
PAD = 12
HINT = "⌃⌥T 读取 · ⌃⌥R 替换 · ⌃⌥S 朗读"
LANG_PILLS = [("粵", "粤语"), ("FR", "Français"), ("DE", "Deutsch")]

THEMES = {
    "light": dict(
        bg="rgba(252,252,250,0.97)", border="#e3e1dc", text="#1d1d1f", sub="#8a8a8e", ruby="#d0661f",
        hover="rgba(0,0,0,0.06)", pill_on="#1d1d1f", pill_on_text="#ffffff", accent="#d0661f",
        accent_text="#ffffff", divider="#ebe9e4",
    ),
    "dark": dict(
        bg="rgba(32,32,34,0.97)", border="#3a3a3d", text="#f2f2f2", sub="#8e8e93", ruby="#f0a15e",
        hover="rgba(255,255,255,0.08)", pill_on="#f2f2f2", pill_on_text="#1d1d1f", accent="#f0a15e",
        accent_text="#1d1d1f", divider="#3a3a3d",
    ),
}


def is_dark() -> bool:
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def is_cjk(ch: str) -> bool:
    return "㐀" <= ch <= "鿿" or "豈" <= ch <= "﫿" or "\U00020000" <= ch <= "\U0003134f"


# ---------------------------------------------------------------- ruby (jyutping over characters)
class RubyView(QWidget):
    """Each character with its Jyutping above it, wrapped to a fixed width. Click a character to hear it."""

    def __init__(self, width: int):
        super().__init__()
        self.chunks = []
        self.boxes = []
        self.f_main = QFont("PingFang HK", 20)
        self.f_ruby = QFont("Menlo", 10)
        self.fm_main = QFontMetrics(self.f_main)
        self.fm_ruby = QFontMetrics(self.f_ruby)
        self.colors = THEMES["light"]
        self.setFixedWidth(width)
        self.setFixedHeight(0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_theme(self, t):
        self.colors = t
        self.update()

    def set_text(self, text: str):
        chunks = []
        for ch, jp in ToJyutping.get_jyutping_list(text):
            # keep runs of non-Chinese characters (words, numbers, punctuation) together
            if jp is None and chunks and chunks[-1][1] is None and not is_cjk(ch) and ch != "\n":
                chunks[-1] = (chunks[-1][0] + ch, None)
            else:
                chunks.append((ch, jp))
        self.chunks = chunks
        self.boxes, h = self._layout(self.width())
        self.setFixedHeight(h)
        self.update()

    def _layout(self, width: int):
        line_h = self.fm_ruby.height() + self.fm_main.height() + 8
        x, y, boxes = 0, 0, []
        for text, jp in self.chunks:
            if text == "\n":
                x, y = 0, y + line_h
                continue
            w = max(self.fm_main.horizontalAdvance(text), self.fm_ruby.horizontalAdvance(jp or "")) + 4
            if x + w > width and x > 0:
                x, y = 0, y + line_h
            boxes.append((QRect(x, y, w, line_h), (text, jp)))
            x += w
        return boxes, (y + line_h if self.chunks else 0)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        rh = self.fm_ruby.height()
        for rect, (text, jp) in self.boxes:
            if jp:
                p.setFont(self.f_ruby)
                p.setPen(QColor(self.colors["ruby"]))
                p.drawText(QRect(rect.x(), rect.y(), rect.width(), rh), Qt.AlignmentFlag.AlignHCenter, jp)
            p.setFont(self.f_main)
            p.setPen(QColor(self.colors["text"]))
            p.drawText(
                QRect(rect.x(), rect.y() + rh + 1, rect.width(), self.fm_main.height()),
                Qt.AlignmentFlag.AlignHCenter,
                text,
            )

    def mousePressEvent(self, e):
        for rect, (text, jp) in self.boxes:
            if jp and rect.contains(e.position().toPoint()):
                macos.speak(text, "zh_HK", rate=120)
                return
        e.ignore()  # let the card handle it (dragging)


# ---------------------------------------------------------------- main window
class Bridge(QObject):
    captured = pyqtSignal(str, int)  # text, pid of source app
    translated = pyqtSignal(int, str)  # request id, result
    status = pyqtSignal(str)


def _btn(text, obj, tip=None, checkable=False):
    b = QPushButton(text)
    b.setObjectName(obj)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setCheckable(checkable)
    if tip:
        b.setToolTip(tip)
    return b


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("粤提示")
        self.setWindowFlags(
            Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.settings = QSettings("yuetype", "yuetype")

        self.bridge = Bridge()
        self.bridge.captured.connect(self.on_captured)
        self.bridge.translated.connect(self.on_translated)
        self.bridge.status.connect(self.set_status)

        self.req_id = 0
        self.result = ""
        self.target_pid = None  # app whose input we read last (WhatsApp etc.)
        self.last_seen = None
        self.pending = False
        self.ignore_text = None
        self.current_lang = self.settings.value("lang", "粤语")
        if self.current_lang not in LANGS:
            self.current_lang = "粤语"

        inner = WIDTH - 2 * PAD

        # ---- header: language pills · follow toggle · close
        header = QHBoxLayout()
        header.setSpacing(4)
        self.lang_group = QButtonGroup(self)
        for short, name in LANG_PILLS:
            b = _btn(short, "pill", tip=name, checkable=True)
            b.setChecked(name == self.current_lang)
            b.clicked.connect(lambda _=False, n=name: self.set_lang(n))
            self.lang_group.addButton(b)
            header.addWidget(b)
        header.addStretch()
        self.auto = _btn("跟随", "toggle", tip="自动跟随其他软件的输入框（WhatsApp 不支持，请用 ⌃⌥T）", checkable=True)
        self.auto.setChecked(self.settings.value("auto", True, type=bool))
        self.auto.toggled.connect(lambda v: self.settings.setValue("auto", v))
        header.addWidget(self.auto)
        b_close = _btn("✕", "icon", tip="退出")
        b_close.clicked.connect(QApplication.quit)
        header.addWidget(b_close)

        # ---- source text
        self.src = QPlainTextEdit()
        self.src.setObjectName("src")
        self.src.setPlaceholderText("在这里输入，或在其他软件里按 ⌃⌥T")
        self.src.setFixedSize(inner, 40)
        self.src.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.src.installEventFilter(self)

        self.divider = QFrame()
        self.divider.setObjectName("divider")
        self.divider.setFixedSize(inner, 1)

        # ---- result
        self.ruby = RubyView(inner)
        self.plain = QLabel()
        self.plain.setObjectName("plain")
        self.plain.setWordWrap(True)
        self.plain.setFixedWidth(inner)
        self.plain.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.empty = QLabel(f"译文会显示在这里\n{HINT}")
        self.empty.setObjectName("empty")
        self.plain.hide()
        self.ruby.hide()

        # ---- footer: actions · status · replace
        footer = QHBoxLayout()
        footer.setSpacing(2)
        b_speak = _btn("朗读", "ghost", tip="⌃⌥S")
        b_slow = _btn("慢读", "ghost")
        b_copy = _btn("复制", "ghost")
        b_speak.clicked.connect(lambda: self.speak())
        b_slow.clicked.connect(lambda: self.speak(rate=110))
        b_copy.clicked.connect(self.copy)
        self.statusl = QLabel()
        self.statusl.setObjectName("status")
        self.statusl.setFixedWidth(118)
        b_replace = _btn("替换", "primary", tip="替换输入框内容 ⌃⌥R")
        b_replace.clicked.connect(self.replace)
        for w in (b_speak, b_slow, b_copy):
            footer.addWidget(w)
        footer.addSpacing(6)
        footer.addWidget(self.statusl)
        footer.addStretch()
        footer.addWidget(b_replace)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(PAD, 10, PAD, 10)
        lay.setSpacing(8)
        lay.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        lay.addLayout(header)
        lay.addWidget(self.src)
        lay.addWidget(self.divider)
        lay.addWidget(self.empty)
        lay.addWidget(self.ruby)
        lay.addWidget(self.plain)
        lay.addLayout(footer)

        self.set_status("")
        self.apply_theme()
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _: self.apply_theme())

        self.poll = QTimer(self)
        self.poll.timeout.connect(self.poll_focused)
        self.poll.start(700)

        self.restore_position()

    # ---------------------------------------------------------------- look & feel
    def apply_theme(self):
        t = THEMES["dark" if is_dark() else "light"]
        self.theme = t
        self.ruby.set_theme(t)
        self.setStyleSheet(f"""
            QWidget {{ color: {t['text']}; font-size: 12px; }}
            QToolTip {{ color: {t['text']}; background: {t['bg']}; border: 1px solid {t['border']}; }}
            QPushButton {{ border: none; border-radius: 6px; padding: 3px 8px; background: transparent; }}
            QPushButton:hover {{ background: {t['hover']}; }}
            QPushButton#pill {{ color: {t['sub']}; font-weight: 600; padding: 2px 8px; min-width: 18px; }}
            QPushButton#pill:checked {{ background: {t['pill_on']}; color: {t['pill_on_text']}; }}
            QPushButton#toggle {{ color: {t['sub']}; padding: 2px 8px; }}
            QPushButton#toggle:checked {{ color: {t['accent']}; }}
            QPushButton#icon {{ color: {t['sub']}; padding: 2px 6px; }}
            QPushButton#ghost {{ color: {t['sub']}; padding: 3px 6px; }}
            QPushButton#ghost:hover {{ color: {t['text']}; }}
            QPushButton#primary {{ background: {t['accent']}; color: {t['accent_text']}; font-weight: 600;
                                   padding: 4px 14px; border-radius: 7px; }}
            QPushButton#primary:hover {{ background: {t['accent']}; }}
            QPlainTextEdit#src {{ background: transparent; border: none; color: {t['sub']}; font-size: 13px;
                                  padding: 0; }}
            QFrame#divider {{ background: {t['divider']}; border: none; }}
            QLabel#plain {{ font-size: 17px; }}
            QLabel#empty {{ color: {t['sub']}; font-size: 12px; padding: 4px 0; line-height: 150%; }}
            QLabel#status {{ color: {t['sub']}; font-size: 10px; }}
        """)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)
        p.fillPath(path, QColor.fromString(self._rgba(self.theme["bg"])))
        p.setPen(QPen(QColor(self.theme["border"]), 1))
        p.drawPath(path)

    @staticmethod
    def _rgba(css):  # "rgba(r,g,b,a)" -> "#AARRGGBB"
        r, g, b, a = [float(x) for x in css[5:-1].split(",")]
        return f"#{int(a * 255):02x}{int(r):02x}{int(g):02x}{int(b):02x}"

    # drag the card anywhere that isn't a button / text box
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.windowHandle():
            self.windowHandle().startSystemMove()

    def moveEvent(self, e):
        self.settings.setValue("pos", self.pos())
        super().moveEvent(e)

    def restore_position(self):
        pos = self.settings.value("pos", type=QPoint)
        screen = QGuiApplication.primaryScreen().availableGeometry()
        if pos is None or pos.isNull() or not screen.adjusted(-50, -50, 50, 50).contains(pos):
            pos = QPoint(screen.right() - WIDTH - 24, screen.top() + 24)
        self.move(pos)

    # ---------------------------------------------------------------- helpers
    @property
    def lang_info(self):
        return LANGS[self.current_lang]

    def set_lang(self, name):
        self.current_lang = name
        self.settings.setValue("lang", name)
        self.do_translate()

    def set_status(self, s):
        fm = QFontMetrics(self.statusl.font())
        self.statusl.setText(fm.elidedText(s, Qt.TextElideMode.ElideRight, self.statusl.width()))
        self.statusl.setToolTip(s)

    def flash_status(self, s, ms=2500):
        self.set_status(s)
        QTimer.singleShot(ms, lambda: self.set_status(""))

    def eventFilter(self, obj, e):
        if obj is self.src and e.type() == e.Type.KeyPress:
            if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.do_translate()
                return True
        return super().eventFilter(obj, e)

    # ---------------------------------------------------------------- auto-follow (Accessibility)
    def poll_focused(self):
        if not self.auto.isChecked():
            return
        try:
            text, pid = macos.read_focused_text()
        except Exception as ex:  # an uncaught exception in a Qt timer slot aborts the whole app
            print(f"[poll] 读取输入框出错: {ex!r}", flush=True)
            return
        if text is None or pid in (None, macos.MY_PID):
            return
        text = text.strip()
        if text == self.ignore_text:
            return
        if text != self.last_seen:
            self.last_seen = text
            self.pending = True  # wait one more tick so we only translate once you pause typing
            return
        if self.pending and text:
            self.pending = False
            self.on_captured(text, pid)

    # ---------------------------------------------------------------- hotkeys (background threads)
    def hk_capture(self):
        text, pid = macos.read_focused_text()
        print(f"[capture] 快捷键触发；辅助功能读到={text!r} pid={pid}", flush=True)
        if pid == macos.MY_PID:
            return
        if not text:
            text = macos.capture_by_copy()
            pid = macos.frontmost_pid()
        if text and text.strip():
            self.bridge.captured.emit(text.strip(), pid or 0)
        else:
            self.bridge.status.emit("没有读到输入框内容")

    def _log(self, msg):
        print(msg, flush=True)
        self.bridge.status.emit(msg.removeprefix("[replace] "))

    def hk_replace(self):
        print(f"[replace] 快捷键触发；当前译文={self.result!r} 前台pid={macos.frontmost_pid()}", flush=True)
        if not self.result:
            self._log("[replace] 还没有译文")
            return
        self.ignore_text = self.result
        macos.replace_input(self.result, log=self._log)

    def hk_speak(self):
        self.speak()

    # ---------------------------------------------------------------- actions
    def on_captured(self, text, pid):
        if pid and pid != macos.MY_PID:
            self.target_pid = pid
        self.src.setPlainText(text[:MAX_CHARS])
        self.do_translate()

    def do_translate(self):
        text = self.src.toPlainText().strip()
        if not text:
            return
        self.req_id += 1
        rid, lang = self.req_id, self.current_lang
        self.set_status("翻译中…")

        def work():
            try:
                self.bridge.translated.emit(rid, translate(text, lang))
            except Exception as ex:  # network errors, quota, etc.
                print(f"[translate] {ENGINE_NAMES[current_engine()]} 出错: {ex!r}", flush=True)
                self.bridge.status.emit(f"翻译失败：{ex}")

        threading.Thread(target=work, daemon=True).start()

    def on_translated(self, rid, result):
        if rid != self.req_id:
            return  # a newer request is in flight
        self.result = result
        self.empty.hide()
        self.ruby.setToolTip(f"由{ENGINE_NAMES[current_engine()]}翻译")
        self.plain.setToolTip(f"由{ENGINE_NAMES[current_engine()]}翻译")
        if self.lang_info[0]:
            self.plain.hide()
            self.ruby.set_text(result)
            self.ruby.show()
        else:
            self.ruby.hide()
            self.plain.setText(result)
            self.plain.show()
        self.set_status("")

    def speak(self, rate=160):
        if self.result:
            macos.speak(self.result, self.lang_info[1], rate)

    def copy(self):
        if self.result:
            macos.clip_set(self.result)
            self.flash_status("已复制")

    def replace(self):
        print(f"[replace] 按钮触发；当前译文={self.result!r} 目标pid={self.target_pid}", flush=True)
        if not self.result:
            self._log("[replace] 还没有译文")
            return
        if not self.target_pid:
            self._log("[replace] 请先在目标软件里按 ⌃⌥T")
            return
        self.ignore_text = self.result
        macos.activate_app(self.target_pid)  # main thread only
        threading.Thread(
            target=macos.replace_input, args=(self.result, self.target_pid, self._log), daemon=True
        ).start()


def main():
    app = QApplication(sys.argv)
    NSApplication.sharedApplication().setActivationPolicy_(1)  # accessory: no Dock icon
    w = Window()

    if not macos.ensure_accessibility():
        w.set_status("⚠️ 需要辅助功能权限")
        print("⚠️ 请在 系统设置 → 隐私与安全性 → 辅助功能 里允许你的终端，然后重启", flush=True)

    macos.refresh_layout()  # main thread; keep it fresh in case the keyboard layout changes
    layout_timer = QTimer()
    layout_timer.timeout.connect(macos.refresh_layout)
    layout_timer.start(3000)

    M = macos.CTRL | macos.ALT
    tap = macos.HotkeyTap({("t", M): w.hk_capture, ("r", M): w.hk_replace, ("s", M): w.hk_speak})
    if not tap.start():
        w.set_status("⚠️ 快捷键不可用")
        print("⚠️ 全局快捷键不可用：需要辅助功能 / 输入监控权限", flush=True)

    print(f"翻译引擎: {ENGINE_NAMES[current_engine()]}", flush=True)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
