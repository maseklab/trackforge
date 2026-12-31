"""The window of Windows for choosing a folder; prints the chosen path (nothing when it was closed)."""
import sys
import tkinter
from tkinter import filedialog

if sys.platform == "win32":
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
r = tkinter.Tk()
r.withdraw()
r.attributes("-topmost", True)
r.update()
p = filedialog.askdirectory(parent=r, title=sys.argv[1] if len(sys.argv) > 1 else "TrackForge", mustexist=True)
if p:
    sys.stdout.buffer.write((p.replace("/", "\\") if sys.platform == "win32" else p).encode("utf-8"))
    sys.stdout.flush()
