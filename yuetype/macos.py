"""macOS glue: global hotkeys, reading the focused text field, simulated keystrokes, clipboard, TTS."""
import os
import re
import subprocess
import threading
import time

import Quartz
from AppKit import (
    NSApplicationActivateIgnoringOtherApps,
    NSPasteboard,
    NSPasteboardTypeString,
    NSRunningApplication,
    NSWorkspace,
)
from ApplicationServices import (
    AXIsProcessTrustedWithOptions,
    AXUIElementCopyAttributeValue,
    AXUIElementCreateSystemWide,
    AXUIElementGetPid,
    AXUIElementSetAttributeValue,
    AXValueCreate,
    AXValueGetValue,
    kAXFocusedUIElementAttribute,
    kAXPositionAttribute,
    kAXSizeAttribute,
    kAXValueCGPointType,
    kAXValueCGSizeType,
    kAXRoleAttribute,
    kAXSelectedTextAttribute,
    kAXSelectedTextRangeAttribute,
    kAXTrustedCheckOptionPrompt,
    kAXValueAttribute,
    kAXValueCFRangeType,
)

MY_PID = os.getpid()

from .keymap import layout_map

# Non-character keys have fixed codes; letters are looked up in the CURRENT keyboard layout
# (hard-coded QWERTY codes turned ⌘A into ⌘Q on a French AZERTY keyboard and quit apps).
FIXED_KC = {"right": 124}
_layout: dict[str, int] = {}


def refresh_layout():
    """Re-read the keyboard layout. The system API is MAIN-THREAD ONLY, so call this from the main
    thread (at startup and periodically); background threads only read the cached copy."""
    global _layout
    m = layout_map()
    if m:
        _layout = m


def keycode(key: str) -> int:
    if key in FIXED_KC:
        return FIXED_KC[key]
    code = _layout.get(key)
    if code is None:
        raise RuntimeError(f"当前键盘布局里找不到按键 {key!r}")
    return code

CMD = Quartz.kCGEventFlagMaskCommand
CTRL = Quartz.kCGEventFlagMaskControl
ALT = Quartz.kCGEventFlagMaskAlternate
SHIFT = Quartz.kCGEventFlagMaskShift
MODS = CMD | CTRL | ALT | SHIFT


def ensure_accessibility() -> bool:
    """Returns True if trusted; otherwise pops the system permission prompt."""
    return bool(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True}))


# ---------------------------------------------------------------- reading input
TEXT_ROLES = {"AXTextArea", "AXTextField", "AXComboBox", "AXSearchField"}


def read_focused_text():
    """Read the focused text field of whatever app is in front, via Accessibility.
    Returns (text, pid) or (None, pid) if it isn't a readable text field."""
    sysw = AXUIElementCreateSystemWide()
    err, el = AXUIElementCopyAttributeValue(sysw, kAXFocusedUIElementAttribute, None)
    if err or el is None:
        return None, None
    _, pid = AXUIElementGetPid(el, None)
    _, role = AXUIElementCopyAttributeValue(el, kAXRoleAttribute, None)
    if role not in TEXT_ROLES:
        return None, pid
    err, val = AXUIElementCopyAttributeValue(el, kAXValueAttribute, None)
    if err or not isinstance(val, str):
        return None, pid
    return str(val), pid


def focused_frame():
    """Screen frame (x, y, w, h; top-left origin like Qt) of the focused element, or None."""
    sysw = AXUIElementCreateSystemWide()
    err, el = AXUIElementCopyAttributeValue(sysw, kAXFocusedUIElementAttribute, None)
    if err or el is None:
        return None
    e1, pos = AXUIElementCopyAttributeValue(el, kAXPositionAttribute, None)
    e2, size = AXUIElementCopyAttributeValue(el, kAXSizeAttribute, None)
    if e1 or e2 or pos is None or size is None:
        return None
    ok1, p = AXValueGetValue(pos, kAXValueCGPointType, None)
    ok2, sz = AXValueGetValue(size, kAXValueCGSizeType, None)
    if not (ok1 and ok2):
        return None
    return float(p.x), float(p.y), float(sz.width), float(sz.height)


def float_everywhere(win_id) -> bool:
    """Make a Qt window visible on every Space and above full-screen apps, without taking focus.
    `win_id` is QWidget.winId() (an NSView pointer). Call after the window is shown."""
    import objc
    from AppKit import (
        NSStatusWindowLevel,
        NSWindowCollectionBehaviorCanJoinAllSpaces,
        NSWindowCollectionBehaviorFullScreenAuxiliary,
    )
    view = objc.objc_object(c_void_p=int(win_id))
    win = view.window() if view is not None else None
    if win is None:
        return False
    win.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary)
    win.setLevel_(NSStatusWindowLevel)
    win.setHidesOnDeactivate_(False)
    return True


# ---------------------------------------------------------------- open at login
AGENT_ID = "io.github.ziyang-xu.yuetype"
AGENT = os.path.expanduser(f"~/Library/LaunchAgents/{AGENT_ID}.plist")


def app_bundle():
    """The .app we were started from (its launcher exports the path), else None."""
    return os.environ.get("YUETYPE_APP")


def login_item_enabled() -> bool:
    return os.path.exists(AGENT)


def set_login_item(on: bool):
    """A LaunchAgent that opens the app at login through LaunchServices (so macOS sees the app,
    and the Accessibility permission granted to it applies)."""
    if not on:
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", AGENT], capture_output=True)
        if os.path.exists(AGENT):
            os.remove(AGENT)
        return
    bundle = app_bundle()
    if not bundle:
        raise RuntimeError("只有从 粤提示.app 启动时才能设置开机启动")
    os.makedirs(os.path.dirname(AGENT), exist_ok=True)
    with open(AGENT, "w") as f:
        f.write(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{AGENT_ID}</string>
  <key>ProgramArguments</key><array><string>/usr/bin/open</string><string>-g</string><string>{bundle}</string></array>
  <key>RunAtLoad</key><true/>
</dict></plist>
""")


def frontmost_pid():
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return app.processIdentifier() if app else None


# ---------------------------------------------------------------- keystrokes
_src = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStatePrivate)


# "pid": send keystrokes straight to that process; "hid": inject at the hardware level (goes to
# whatever window the system thinks has keyboard focus — which turned out to be unreliable).
KEY_ROUTE = "pid"


def press(key: str, flags: int = 0, pid=None):
    code = keycode(key)
    if flags & CMD and code in (_layout.get("q"), _layout.get("w"), None):
        raise RuntimeError("安全保护：拒绝发送 ⌘Q / ⌘W")  # never quit or close someone's app
    pid = pid or frontmost_pid()
    for down in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(_src, code, down)
        Quartz.CGEventSetFlags(ev, flags)
        if KEY_ROUTE == "pid" and pid:
            Quartz.CGEventPostToPid(pid, ev)
        else:
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
        time.sleep(0.01)


def top_window_owner():
    """(app name, pid) owning the top-most normal on-screen window — what the user actually sees in front."""
    wins = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID
    )
    for w in wins or []:
        if w.get("kCGWindowLayer") == 0 and w.get("kCGWindowOwnerPID") != MY_PID:
            return w.get("kCGWindowOwnerName"), w.get("kCGWindowOwnerPID")
    return None, None


def wait_modifiers_released(timeout=1.0):
    """Wait until the user lets go of ⌃⌥ so they don't mix into our simulated ⌘ keys."""
    end = time.time() + timeout
    while time.time() < end:
        flags = Quartz.CGEventSourceFlagsState(Quartz.kCGEventSourceStateHIDSystemState)
        if not flags & MODS:
            return
        time.sleep(0.02)


# ---------------------------------------------------------------- clipboard
_pb = NSPasteboard.generalPasteboard()


def clip_get():
    return _pb.stringForType_(NSPasteboardTypeString)


def clip_set(s):
    _pb.clearContents()
    if s is not None:
        _pb.setString_forType_(s, NSPasteboardTypeString)


def capture_by_copy():
    """Fallback for apps whose text field can't be read via Accessibility: ⌘A ⌘C → read clipboard."""
    saved = clip_get()
    before = _pb.changeCount()
    wait_modifiers_released()
    press("a", CMD)
    press("c", CMD)
    text = None
    for _ in range(25):
        time.sleep(0.02)
        if _pb.changeCount() != before:
            text = clip_get()
            break
    press("right")  # collapse the selection so the next keystroke doesn't wipe the text
    clip_set(saved)
    return text


def activate_app(pid):
    """Bring another app to the front. MUST be called on the main thread (AppKit)."""
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app:
        app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)


def replace_input(text: str, target_pid=None, log=print) -> bool:
    """Replace the content of the front app's input field with `text` by pasting (⌘A ⌘V).
    Runs on a background thread; if `target_pid` is given, the caller must already have asked
    for that app to be activated (on the main thread) — here we only wait for it."""
    if target_pid and target_pid != frontmost_pid():
        for _ in range(40):  # wait up to 1s for the app to really come to front
            if frontmost_pid() == target_pid:
                break
            time.sleep(0.025)
        else:
            log(f"[replace] 目标程序没能切到前台 (pid {target_pid})，已取消")
            return False
        time.sleep(0.2)  # let it restore keyboard focus to its input field

    saved = clip_get()
    clip_set(text)
    wait_modifiers_released()
    dest = frontmost_pid()
    held = Quartz.CGEventSourceFlagsState(Quartz.kCGEventSourceStateHIDSystemState) & MODS
    log(f"[replace] 此刻物理按住的修饰键: {'无' if not held else hex(held)}")
    log(f"[replace] 发送 ⌘A ⌘V → pid {dest}（{KEY_ROUTE} 方式），剪贴板现在是 {clip_get()!r}")
    press("a", CMD, pid=dest)
    time.sleep(0.15)
    press("v", CMD, pid=dest)
    # Some apps (WhatsApp included) read the clipboard asynchronously; restoring it too soon
    # makes them paste the *old* clipboard. Give it a generous delay.
    time.sleep(1.0)
    after, pid = read_focused_text()
    clip_set(saved)
    if after is None:
        log(f"[replace] 已粘贴（无法读回输入框验证，pid {pid}）")
        return True
    if after.strip() == text.strip():
        log("[replace] 粘贴成功")
        return True
    # No Accessibility-write fallback: writing AX attributes can crash some apps (e.g. Catalyst ones).
    log(f"[replace] 粘贴后输入框内容不对：{after[:40]!r}")
    return False


# ---------------------------------------------------------------- global hotkeys
class HotkeyTap:
    """Global hotkeys via a CGEventTap. `bindings` maps (keyname, modifier flags) -> callback.
    Matching key presses are swallowed so they don't reach the app in front."""

    def __init__(self, bindings):
        self.bindings = {(keycode(k), m): cb for (k, m), cb in bindings.items()}
        self.tap = None

    def _cb(self, proxy, etype, event, refcon):
        if etype in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            Quartz.CGEventTapEnable(self.tap, True)
            return event
        code = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
        flags = Quartz.CGEventGetFlags(event) & MODS
        cb = self.bindings.get((code, flags))
        if cb is None:
            return event
        if not Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventAutorepeat):
            threading.Thread(target=cb, daemon=True).start()
        return None

    def start(self) -> bool:
        self.tap = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap,
            Quartz.kCGHeadInsertEventTap,
            Quartz.kCGEventTapOptionDefault,
            Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown),
            self._cb,
            None,
        )
        if self.tap is None:
            return False

        def run():
            src = Quartz.CFMachPortCreateRunLoopSource(None, self.tap, 0)
            Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), src, Quartz.kCFRunLoopCommonModes)
            Quartz.CGEventTapEnable(self.tap, True)
            Quartz.CFRunLoopRun()

        threading.Thread(target=run, daemon=True).start()
        return True


# ---------------------------------------------------------------- speech
_say_proc = None
_voices = None


def _voice_for(locale: str):
    global _voices
    if _voices is None:
        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
        _voices = []
        for line in out.splitlines():
            m = re.match(r"^(.+?)\s+([a-z]{2,3}_[A-Z0-9]+)\s+#", line)
            if m:
                _voices.append((m.group(1).strip(), m.group(2)))
    prefs = {"zh_HK": ["Sinji"], "fr_FR": ["Thomas", "Amélie"], "de_DE": ["Anna"]}
    names = [n for n, loc in _voices if loc == locale]
    for p in prefs.get(locale, []):
        for n in names:
            if n.startswith(p):
                return n
    return names[0] if names else None


def speak(text: str, locale: str, rate: int = 160):
    global _say_proc
    if _say_proc and _say_proc.poll() is None:
        _say_proc.terminate()
    voice = _voice_for(locale)
    args = ["say", "-r", str(rate)] + (["-v", voice] if voice else []) + [text]
    _say_proc = subprocess.Popen(args)
