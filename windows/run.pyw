"""TrackForge as an application for Windows: the supervisor.

  TrackForge.exe → pythonw run.pyw [--background] [--open FILE] → the server (trackforge_web.desktop) in its own environment

It prepares the libraries on the first start, starts the server, opens the window, starts the server again when it falls, and exchanges
the program for a newer version. When the new one does not start, the old one is put back. Only the standard library; everything it
needs is in memory before the folder of the program is moved. Runs also on Linux – that is how it is tested."""
import os
import subprocess
import sys
import threading
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tfenv as E                                               # noqa: E402

LANG = "en"
TEXTS = {
    "title": ("Preparing TrackForge", "Příprava TrackForge"),
    "first": ("This happens only once.", "Stane se to jen jednou."),
    "venv": ("Preparing its own folder for libraries…", "Připravuji vlastní složku pro knihovny…"),
    "pip": ("Downloading libraries…", "Stahuji knihovny…"),
    "pip_install": ("Installing libraries…", "Instaluji knihovny…"),
    "check": ("Trying them out…", "Zkouším, že fungují…"),
    "start": ("Starting…", "Spouštím…"),
    "failed": ("TrackForge could not be started", "TrackForge se nepodařilo spustit"),
    "why_venv": ("Python could not prepare a folder for libraries.", "Python nedokázal připravit složku pro knihovny."),
    "why_pip": ("The libraries could not be downloaded. Check the internet connection and start TrackForge again.",
                "Knihovny se nepodařilo stáhnout. Zkontrolujte připojení k internetu a spusťte TrackForge znovu."),
    "why_import": ("The libraries were installed but do not work.", "Knihovny se nainstalovaly, ale nefungují."),
    "why_server": ("The program ended right after it had started.", "Program skončil hned po spuštění."),
    "log": ("Details:", "Podrobnosti:"),
}


def t(key):
    return TEXTS[key][LANG == "cs"]


def language():
    want = (E.read_json(os.path.join(E.home(), "desktop.json")) or {}).get("lang") or os.environ.get("TRACKFORGE_LANG")
    if want:
        return "cs" if want == "cs" else "en"
    if E.WIN:
        import ctypes
        return "cs" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF in (0x05, 0x1B) else "en"      # Czech, Slovak
    return "cs" if os.environ.get("LANG", "").startswith(("cs", "sk")) else "en"


def note(text):
    """A line for the log of the supervisor."""
    try:
        os.makedirs(os.path.join(E.data(), "logs"), exist_ok=True)
        with open(os.path.join(E.data(), "logs", "start.txt"), "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text.rstrip() + "\n")
    except OSError:
        pass


# --- what the user sees -------------------------------------------------------------------------------
class Splash:
    """A small window while libraries are prepared. Without Tk (or a screen) the work goes on without it."""

    def __init__(self):
        self.root, self.text = None, ("", "")
        try:
            import tkinter as tk
            from tkinter import ttk
            if E.WIN:
                import ctypes
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            r = self.root = tk.Tk()
        except Exception as e:
            note(f"no window: {e}")
            self.root = None
            return
        r.title("TrackForge")
        r.configure(bg="#020617")
        k = r.winfo_fpixels("1i") / 96
        w, h = int(440 * k), int(190 * k)
        r.geometry(f"{w}x{h}+{(r.winfo_screenwidth() - w) // 2}+{(r.winfo_screenheight() - h) // 3}")
        r.resizable(False, False)
        try:
            r.iconbitmap(os.path.join(E.APP, "windows", "trackforge.ico"))
        except Exception:
            pass
        lab = lambda size, colour, **o: tk.Label(r, bg="#020617", fg=colour, font=("Segoe UI", size, *o.pop("style", ())), anchor="w", justify="left", **o)       # noqa: E731
        lab(14, "#f1f5f9", style=("bold",), text=t("title")).pack(fill="x", padx=int(24 * k), pady=(int(22 * k), int(6 * k)))
        self.step = lab(10, "#cbd5e1", text="")
        self.step.pack(fill="x", padx=int(24 * k))
        s = ttk.Style(r)
        s.theme_use("clam")
        s.configure("T.Horizontal.TProgressbar", troughcolor="#1e293b", background="#0ea5e9", bordercolor="#020617", lightcolor="#0ea5e9", darkcolor="#0ea5e9")
        bar = ttk.Progressbar(r, mode="indeterminate", style="T.Horizontal.TProgressbar")
        bar.pack(fill="x", padx=int(24 * k), pady=int(16 * k))
        bar.start(12)
        lab(9, "#94a3b8", text=t("first")).pack(fill="x", padx=int(24 * k))
        r.protocol("WM_DELETE_WINDOW", lambda: None)            # the work cannot be left half done

    def say(self, step, detail=""):
        self.text = (step, detail)
        note(f"{step} {detail}")

    def during(self, work):
        """Runs work(say) in its own thread and keeps the window alive; returns its result or raises its error."""
        box = {}

        def go():
            try:
                box["r"] = work(self.say)
            except BaseException as e:
                box["e"] = e
        th = threading.Thread(target=go, daemon=True)
        th.start()
        if self.root:
            def tick():
                step, detail = self.text
                if step in TEXTS:
                    self.step.configure(text=t(step) + (f"  {detail}" if detail else ""))
                if th.is_alive():
                    self.root.after(120, tick)
                else:
                    self.root.quit()
            tick()
            self.root.mainloop()
        th.join()
        if "e" in box:
            raise box["e"]
        return box["r"]

    def close(self):
        if self.root:
            self.root.destroy()
            self.root = None


def complain(why, detail=""):
    text = t(why) + (f"\n\n{t('log')}\n{detail.strip()[-700:]}" if detail.strip() else "")
    note(f"{why}: {detail}")
    if E.WIN and not os.environ.get("TRACKFORGE_QUIET"):
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, t("failed"), 0x10 | 0x10000)
    else:
        print(t("failed") + ": " + text, file=sys.stderr)


def edge():
    for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        p = os.path.join(os.environ.get(k) or "", "Microsoft", "Edge", "Application", "msedge.exe")
        if os.environ.get(k) and os.path.exists(p):
            return p
    return None


def show(port):
    """The pages in a window of their own (Edge without its bars), or in the usual browser."""
    url = f"http://127.0.0.1:{port}/"
    if os.environ.get("TRACKFORGE_NO_WINDOW"):
        return
    conf = E.read_json(os.path.join(E.home(), "desktop.json")) or {}
    p = edge() if E.WIN and conf.get("window", "app") == "app" else None
    try:
        if p:
            subprocess.Popen([p, f"--app={url}", "--window-size=1440,940"], close_fds=True)
            return
    except OSError as e:
        note(f"Edge: {e}")
    import webbrowser
    webbrowser.open(url)


def front():
    """A window of TrackForge that is open already comes forward; False = there is none."""
    if not E.WIN or os.environ.get("TRACKFORGE_NO_WINDOW"):
        return False
    import ctypes
    from ctypes import wintypes
    u, found = ctypes.windll.user32, []

    def each(h, _):
        kind, title = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, kind, 64)
        u.GetWindowTextW(h, title, 256)
        if u.IsWindowVisible(h) and kind.value.startswith("Chrome_WidgetWin") and title.value.startswith("TrackForge"):
            found.append(h)
        return True
    u.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
    if not found:
        return False
    if u.IsIconic(wintypes.HWND(found[0])):
        u.ShowWindow(wintypes.HWND(found[0]), 9)                # SW_RESTORE
    u.SetForegroundWindow(wintypes.HWND(found[0]))
    return True


def given():
    """A film or a folder from the menu of Explorer: TrackForge.exe --open "D:\\film.mkv". The server finds its path in a file."""
    a = sys.argv
    if "--open" in a[:-1]:
        try:
            E.write_json(os.path.join(E.home(), "open.json"), {"path": a[a.index("--open") + 1], "at": time.time()})
        except OSError as e:
            note(f"open: {e}")


# --- the server ---------------------------------------------------------------------------------------
def running():
    """The port of a server that answers, 0 when there is none."""
    r = E.read_json(os.path.join(E.home(), "running.json")) or {}
    try:
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))         # never through a proxy
        with op.open(f"http://127.0.0.1:{int(r['port'])}/api/health", timeout=3) as a:
            return int(r["port"]) if b'"ok"' in a.read() else 0
    except Exception:
        return 0


class Lock:
    """Only one supervisor; the system lets the lock go also after a crash."""

    def __init__(self):
        os.makedirs(E.home(), exist_ok=True)
        self.fh = open(os.path.join(E.home(), "run.lock"), "a+b")

    def take(self):
        try:
            if E.WIN:
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False


def tail(path, n=1500):
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - n))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def start_server(env):
    try:
        os.remove(os.path.join(E.home(), "running.json"))
    except OSError:
        pass
    os.makedirs(os.path.join(E.data(), "logs"), exist_ok=True)
    out = open(os.path.join(E.data(), "logs", "server.txt"), "wb")
    e = {**os.environ, "PYTHONPATH": E.path_of("app"), "PYTHONUTF8": "1", "TRACKFORGE_DESKTOP": "1", "TRACKFORGE_DATA": E.data(), "TRACKFORGE_HOME": E.home(),
         "TRACKFORGE_APP_LANG": LANG}
    p = subprocess.Popen([E.python_of(env, windowed=True), "-m", "trackforge_web.desktop"], stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=e, cwd=E.home(), **E.HIDDEN)
    out.close()
    return p


def wait_health(p, seconds=120):
    end = time.time() + seconds
    while time.time() < end:
        if p.poll() is not None:
            return 0
        port = running()
        if port:
            return port
        time.sleep(0.25)
    return 0


def main():
    global LANG
    LANG = language()
    quiet = "--background" in sys.argv                          # started with Windows: no window
    given()
    lock = Lock()
    if not lock.take():
        port = running()
        if port and not quiet and not front():
            show(port)
        return 0
    old, trial = E.trial_left() or ("", None)                    # the version being tried for the first time
    if trial:
        note(f"{trial} has not started yet, {old} can still come back")
    falls = []
    rebuilt = ran = False
    while True:
        if trial is None and E.staged():
            old, trial = E.version(E.path_of("app")), E.staged()
            note(f"exchange {old} -> {trial}")
            try:
                E.trial_begins(old, trial)
                E.exchange()
            except OSError as e:
                note(f"the exchange failed: {e}")
                E.trial_ends()
                E.write_json(os.path.join(E.home(), "update_result.json"), {"ok": False, "from": old, "to": trial, "why": "exchange", "detail": str(e)[:300], "at": time.time()})
                trial = None
        app = E.path_of("app")
        try:
            if E.env_ready(app):
                env = E.env_dir(app)
            else:
                sp = Splash()
                try:
                    env = sp.during(lambda say: E.make_env(app, say))
                finally:
                    sp.close()
        except E.EnvError as e:
            if trial:
                back(old, trial, "env", e.args[1])
                trial = None
                continue
            complain("why_" + e.args[0], e.args[1])
            return 1
        p = start_server(env)
        port = wait_health(p)
        log = os.path.join(E.data(), "logs", "server.txt")
        if not port and p.poll() in (E.QUIT, E.UPDATE, E.RESTART):       # the user was quicker
            if p.poll() == E.QUIT:
                return 0
            continue
        if not port:
            if p.poll() is None:
                p.kill()
                p.wait()
            if trial:
                back(old, trial, "start", tail(log))
                trial = None
                continue
            if not rebuilt and ("ModuleNotFoundError" in tail(log, 4000) or "ImportError" in tail(log, 4000)):
                rebuilt = True                                  # the Python of the computer changed under the environment
                note("libraries again: " + tail(log, 300))
                os.remove(os.path.join(env, "ready"))
                continue
            falls = [x for x in falls if time.time() - x < 600] + [time.time()]
            if ran and len(falls) < 4:                          # it did run a moment ago
                note("ended while starting: " + tail(log, 300))
                time.sleep(2)
                continue
            complain("why_server", tail(log))
            return 1
        ran = True
        note(f"{E.version(app)} runs on port {port}")
        if trial:
            E.write_json(os.path.join(E.home(), "update_result.json"), {"ok": True, "from": old, "to": trial, "at": time.time()})
        E.trial_ends()
        if not quiet:
            show(port)
        quiet = True                                            # the next start is not the user's
        E.tidy_envs([env])
        trial = None
        rc = p.wait()
        note(f"the server ended with {rc}")
        if rc == E.QUIT:
            return 0
        if rc in (E.UPDATE, E.RESTART):
            continue
        falls = [x for x in falls if time.time() - x < 600] + [time.time()]
        if len(falls) >= 4:
            complain("why_server", tail(log))
            return 1
        time.sleep(2)


def back(old, new, why, detail):
    note(f"{new} did not start ({why}), {old} is put back: {detail}")
    E.write_json(os.path.join(E.home(), "update_result.json"), {"ok": False, "from": old, "to": new, "why": why, "detail": detail[-800:], "at": time.time()})
    E.go_back()
    E.trial_ends()


if __name__ == "__main__":
    sys.exit(main())
