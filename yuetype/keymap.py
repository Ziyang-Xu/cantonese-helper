"""Map characters to virtual key codes for the *current* keyboard layout.

Virtual key codes are physical key positions: code 0 is 'A' on QWERTY but 'Q' on French AZERTY,
so hard-coding them turns ⌘A into ⌘Q (quit!) on a French keyboard. We ask the system layout instead."""
import ctypes
import ctypes.util

_carbon = ctypes.cdll.LoadLibrary(ctypes.util.find_library("Carbon"))
_cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))

_carbon.TISCopyCurrentASCIICapableKeyboardLayoutInputSource.restype = ctypes.c_void_p
_carbon.TISGetInputSourceProperty.restype = ctypes.c_void_p
_carbon.TISGetInputSourceProperty.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_cf.CFDataGetBytePtr.restype = ctypes.c_void_p
_cf.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
_cf.CFRelease.argtypes = [ctypes.c_void_p]
_carbon.LMGetKbdType.restype = ctypes.c_uint8
_carbon.UCKeyTranslate.argtypes = [
    ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint32,
    ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_ulong,
    ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p,
]
_kUCKeyActionDisplay = 3
_kUCKeyTranslateNoDeadKeysMask = 1
_prop = ctypes.c_void_p.in_dll(_carbon, "kTISPropertyUnicodeKeyLayoutData")


def layout_map() -> dict[str, int]:
    """{lowercase char: keycode} for the current ASCII-capable layout (the one ⌘ shortcuts use)."""
    src = _carbon.TISCopyCurrentASCIICapableKeyboardLayoutInputSource()
    try:
        data = _carbon.TISGetInputSourceProperty(src, _prop)
        if not data:
            return {}
        layout = _cf.CFDataGetBytePtr(data)
        kbd = _carbon.LMGetKbdType()
        out = {}
        for code in range(128):
            dead = ctypes.c_uint32(0)
            buf = (ctypes.c_uint16 * 4)()
            n = ctypes.c_ulong(0)
            err = _carbon.UCKeyTranslate(layout, code, _kUCKeyActionDisplay, 0, kbd,
                                         _kUCKeyTranslateNoDeadKeysMask, ctypes.byref(dead), 4,
                                         ctypes.byref(n), buf)
            if err == 0 and n.value == 1:
                ch = chr(buf[0]).lower()
                out.setdefault(ch, code)
        return out
    finally:
        _cf.CFRelease(src)
