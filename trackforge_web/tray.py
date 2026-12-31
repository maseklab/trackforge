"""Windows: the icon next to the clock. Double click opens the pages, the menu ends the program. Only ctypes, nothing to install."""
import ctypes
import os
import time
from ctypes import wintypes as w

from . import jobs, settings
from .texts import tr
from .update import E

WM_DESTROY, WM_CLOSE, WM_COMMAND, WM_TIMER, WM_APP = 0x2, 0x10, 0x111, 0x113, 0x8000
WM_QUERYENDSESSION, WM_ENDSESSION, WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP, WM_NULL = 0x11, 0x16, 0x202, 0x203, 0x205, 0
ICON_MSG = WM_APP + 1
OPEN, INTAKE, QUIT = 1, 2, 3
LRESULT = ctypes.c_ssize_t
PROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

user = ctypes.WinDLL("user32", use_last_error=True)
shell = ctypes.WinDLL("shell32", use_last_error=True)
kernel = ctypes.WinDLL("kernel32", use_last_error=True)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("proc", PROC), ("cls_extra", ctypes.c_int), ("wnd_extra", ctypes.c_int), ("instance", w.HINSTANCE), ("icon", w.HICON),
                ("cursor", w.HANDLE), ("brush", w.HBRUSH), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("hwnd", w.HWND), ("id", w.UINT), ("flags", w.UINT), ("message", w.UINT), ("icon", w.HICON), ("tip", w.WCHAR * 128), ("state", w.DWORD),
                ("state_mask", w.DWORD), ("info", w.WCHAR * 256), ("version", w.UINT), ("title", w.WCHAR * 64), ("info_flags", w.DWORD), ("guid", ctypes.c_byte * 16),
                ("balloon", w.HICON)]


def _types():
    user.DefWindowProcW.restype = LRESULT
    user.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user.CreateWindowExW.restype = w.HWND
    user.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    user.LoadImageW.restype = w.HANDLE
    user.LoadImageW.argtypes = [w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]
    user.CreatePopupMenu.restype = w.HMENU
    user.AppendMenuW.argtypes = [w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR]
    user.TrackPopupMenu.argtypes = [w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.LPVOID]
    user.DestroyMenu.argtypes = [w.HMENU]
    user.SetForegroundWindow.argtypes = user.DestroyWindow.argtypes = [w.HWND]
    user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user.SetTimer.argtypes = [w.HWND, ctypes.c_size_t, w.UINT, w.LPVOID]
    user.GetMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]
    user.MessageBoxW.argtypes = [w.HWND, w.LPCWSTR, w.LPCWSTR, w.UINT]
    kernel.GetModuleHandleW.restype = w.HMODULE
    kernel.GetModuleHandleW.argtypes = [w.LPCWSTR]
    shell.Shell_NotifyIconW.argtypes = [w.DWORD, ctypes.POINTER(NOTIFYICONDATA)]


def run(end, port, busy, leave, awake):
    """The loop of the main thread until `end` is set. Without a desktop to live on it only waits."""
    _types()
    inst = kernel.GetModuleHandleW(None)
    again = user.RegisterWindowMessageW("TaskbarCreated")               # Explorer was started again: the icon has to be put back
    ico = user.LoadImageW(None, os.path.join(E.APP, "windows", "trackforge.ico"), 1, 0, 0, 0x10 | 0x40)       # from a file, the usual size
    d = NOTIFYICONDATA()

    def show():
        import subprocess
        import sys
        # the supervisor knows how: it finds this server and opens its window
        subprocess.Popen([sys.executable, os.path.join(E.APP, "windows", "run.pyw")], cwd=E.home(), **E.HIDDEN)

    def tip():
        n = jobs.numbers()
        d.tip = ("TrackForge – " + (tr("tray_busy", n["RUNNING"], n["WAITING"]) if n["RUNNING"] or n["WAITING"] else tr("tray_idle")))[:127]
        shell.Shell_NotifyIconW(1, ctypes.byref(d))

    def menu(hwnd):
        m = user.CreatePopupMenu()
        user.AppendMenuW(m, 0, OPEN, tr("tray_open"))
        user.AppendMenuW(m, 0 if settings.get("intake") else 0x8, INTAKE, tr("tray_hold"))
        user.AppendMenuW(m, 0x800, 0, None)
        user.AppendMenuW(m, 0, QUIT, tr("tray_quit"))
        p = w.POINT()
        user.GetCursorPos(ctypes.byref(p))
        user.SetForegroundWindow(hwnd)                                  # otherwise the menu does not close by a click elsewhere
        user.TrackPopupMenu(m, 0x20, p.x, p.y, 0, hwnd, None)
        user.PostMessageW(hwnd, WM_NULL, 0, 0)
        user.DestroyMenu(m)

    def quit_(hwnd):
        if not busy() or user.MessageBoxW(hwnd, tr("tray_quit_busy"), "TrackForge", 0x4 | 0x20 | 0x10000) == 6:
            leave(E.QUIT)

    def proc(hwnd, msg, wp, lp):
        try:
            if msg == ICON_MSG:
                if lp in (WM_LBUTTONUP, WM_LBUTTONDBLCLK) and time.time() - proc.last > 1:
                    proc.last = time.time()
                    show()
                elif lp == WM_RBUTTONUP:
                    menu(hwnd)
                return 0
            if msg == WM_COMMAND:
                if wp & 0xFFFF == OPEN:
                    show()
                elif wp & 0xFFFF == INTAKE:
                    from . import live
                    settings.change({"intake": not settings.get("intake")})
                    live.bump("settings")
                    jobs.QUEUE.wake()
                elif wp & 0xFFFF == QUIT:
                    quit_(hwnd)
                return 0
            if msg == again:
                shell.Shell_NotifyIconW(0, ctypes.byref(d))
                return 0
            if msg == WM_TIMER:
                if end.is_set():
                    user.DestroyWindow(hwnd)
                elif time.time() - proc.told > 3:
                    proc.told = time.time()
                    awake(bool(busy()))
                    tip()
                return 0
            if msg == WM_QUERYENDSESSION:
                return 1
            if msg == WM_ENDSESSION and wp:                             # Windows ends: running work is stopped and goes on next time
                leave(E.QUIT)
                proc.gone = True
                user.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                shell.Shell_NotifyIconW(2, ctypes.byref(d))
                user.PostQuitMessage(0)
                return 0
        except Exception:
            pass
        return user.DefWindowProcW(hwnd, msg, wp, lp)
    proc.last = proc.told = 0.0
    keep = PROC(proc)
    c = WNDCLASS()
    c.proc, c.instance, c.name, c.icon = keep, inst, "TrackForgeTray", ico
    user.RegisterClassW(ctypes.byref(c))
    hwnd = user.CreateWindowExW(0, "TrackForgeTray", "TrackForge", 0, 0, 0, 0, 0, None, None, inst, None)
    if not hwnd:
        end.wait()
        return
    d.size, d.hwnd, d.id, d.flags, d.message, d.icon, d.tip = ctypes.sizeof(d), hwnd, 1, 0x1 | 0x2 | 0x4, ICON_MSG, ico, "TrackForge"
    shell.Shell_NotifyIconW(0, ctypes.byref(d))
    user.SetTimer(hwnd, 1, 400, None)
    m = w.MSG()
    while user.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
        user.TranslateMessage(ctypes.byref(m))
        user.DispatchMessageW(ctypes.byref(m))
