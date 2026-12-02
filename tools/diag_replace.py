"""Compare ways of replacing WhatsApp's input. Type 「测试」 in the box, run this, click into the box within 5 s,
then watch the box: each step pauses 3 s. Report what the box showed after each step."""
import time

from yuetype import macos


def step(msg):
    print(msg, flush=True)


def paste(route, marker, select_all, pid):
    macos.KEY_ROUTE = route
    macos.clip_set(marker)
    if select_all:
        macos.press("a", macos.CMD, pid=pid)
        time.sleep(0.15)
    macos.press("v", macos.CMD, pid=pid)


for i in range(5, 0, -1):
    step(f"{i}… 请点进 WhatsApp 的输入框（里面先打好「测试」）")
    time.sleep(1)

macos.refresh_layout()
pid = macos.frontmost_pid()
saved = macos.clip_get()
tests = [
    ("A", "pid", True, "【A】", "pid 方式 ⌘A+⌘V：成功的话输入框只剩【A】"),
    ("B", "hid", True, "【B】", "hid 方式 ⌘A+⌘V：成功的话输入框只剩【B】"),
    ("C", "pid", False, "【C】", "pid 方式 只按⌘V：成功的话【C】接在后面"),
    ("D", "hid", False, "【D】", "hid 方式 只按⌘V：成功的话【D】接在后面"),
]
for name, route, sel, marker, desc in tests:
    step(f"\n[{name}] {desc}")
    paste(route, marker, sel, pid)
    time.sleep(3)
macos.clip_set(saved)
step("\n完成。请告诉我每一步之后输入框里是什么（或最后输入框的内容 + 中间看到的变化）。")
