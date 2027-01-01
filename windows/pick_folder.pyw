"""The window of Windows for choosing a folder, or a file when its kinds are given; prints the chosen path (nothing when it was closed).

pick_folder.pyw [title [name of the kind, patterns with spaces between them]]"""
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
title = sys.argv[1] if len(sys.argv) > 1 else "TrackForge"
if len(sys.argv) > 3:
    p = filedialog.askopenfilename(parent=r, title=title, filetypes=[(sys.argv[2], sys.argv[3])])
else:
    p = filedialog.askdirectory(parent=r, title=title, mustexist=True)
if p:
    sys.stdout.buffer.write((p.replace("/", "\\") if sys.platform == "win32" else p).encode("utf-8"))
    sys.stdout.flush()
