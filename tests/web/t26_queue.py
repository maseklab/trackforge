"""t26 – the queue of the web application (0.36.0-dev.1).

A  order, postponing, back to the queue, deleting
B  stopping a job at any moment: the film is untouched, nothing unfinished stays
C  pausing a running job and going on
D  the container stops: the job returns to the top without a counted attempt and is finished after the start
E  a hard kill (power cut): the job goes on after the start, after the third time it is an error; other .part files stay
F  a job that crashes, a result that exists already, a film that vanished or changed meanwhile
G  the answer was lost after the film had been replaced; owner and rights of the replaced film; two jobs at once
H  one film in two jobs, a film that changed since its tracks were chosen, a header that is being written when everything is to end"""
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import time

from webcheck import Checker, Server, args, ensure_clean_media, ensure_gap_media, long_film, media_env, media_tool


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def runners(s):
    """Processes of running jobs of this server."""
    r = subprocess.run(["pgrep", "-P", str(s.proc.pid), "-f", "trackforge_web.runner"], capture_output=True, text=True)
    return [int(x) for x in r.stdout.split()]


def main():
    a = args(__doc__)
    c = Checker("t26_queue")
    gap = ensure_gap_media(a.work)
    long = long_film(a.work)
    s = Server(a.work, "t26")
    films = os.path.join(s.media, "Filmy")
    os.makedirs(films)
    big = os.path.join(films, "Long.mkv")
    shutil.copy(long, big)
    for n in "abcde":
        shutil.copy(os.path.join(gap, "library.mkv"), os.path.join(films, f"{n}.mkv"))
    foreign = [os.path.join(films, x) for x in ("download.mkv.part", "_tf_tmp_other.part", "_tf_tmp_12345678.part")]
    for p in foreign:
        with open(p, "wb") as fh:
            fh.write(b"not mine")
    before = sha(big)
    fixed = os.path.join(films, "Long.fixed.mkv")
    try:
        s.start()
        s.ready()
        s.scan()
        act = lambda ids, what: s.api("/api/jobs/action", {"ids": ids, "action": what})[1]["changed"]     # noqa: E731
        order = lambda: "".join(j["name"][0] for j in s.jobs() if j["status"] in ("WAITING", "PAUSED"))    # noqa: E731
        status = lambda i: s.job(i)["status"]                                                              # noqa: E731

        # --- A
        s.api("/api/settings", {"values": {"intake": False}})
        r = s.api("/api/library/queue", {"films": [s.film(f"{n}.mkv")["id"] for n in "abcde"]})[1]
        ids = r["jobs"]
        c.check("A1 five films in the order they were sent", len(ids) == 5 and order() == "abcde", r)
        r = s.api("/api/library/queue", {"films": [s.film("a.mkv")["id"]]})[1]
        c.check("A2 a film is in the queue only once", not r["jobs"] and r["skipped"] == {"queued": 1}, r)
        got = []
        for what, who in (("top", [ids[2]]), ("bottom", [ids[0]]), ("up", [ids[4]]), ("down", [ids[2]]), ("up", [ids[1]]), ("top", [ids[3], ids[4]])):
            act(who, what)
            got.append(order())
        c.check("A3 to the top, bottom, up and down, also several at once", got == ["cabde", "cbdea", "cbeda", "bceda", "bceda", "edbca"], got)
        s.api("/api/jobs/order", {"ids": [ids[0], ids[1]]})
        c.check("A4 dragging: jobs the page did not know stay behind", order() == "abedc", order())
        was = order()
        c.check("A5 postpone, back to the queue: a postponed job keeps its place", act([ids[2], ids[3]], "pause") == 2 and status(ids[2]) == "PAUSED" and act([ids[2]], "requeue") == 1 and order() == was
                and status(ids[3]) == "PAUSED", order())
        c.check("A6 stopping a waiting job, deleting", act([ids[4]], "cancel") == 1 and status(ids[4]) == "CANCELLED" and act([ids[4]], "delete") == 1 and s.api(f"/api/jobs/{ids[4]}")[0] == 404)
        c.check("A7 a deleted job leaves the film to be repaired", s.film("e.mkv")["state"] == "fix")
        c.check("A8 a job can be edited while it waits", s.api(f"/api/jobs/{ids[3]}", {"in_place": True})[0] == 200 and s.job(ids[3])["in_place"] is True)
        act(ids, "delete")
        i = s.api("/api/library/queue", {"films": [s.film("a.mkv")["id"]]})[1]["jobs"][0]
        c.check("A10 the number of a deleted job is never used again", i > max(ids), (i, ids))
        act([i], "delete")
        c.check("A9 with receiving switched off nothing runs", s.state()["jobs"]["RUNNING"] == 0)
        s.api("/api/settings", {"values": {"intake": True}})

        # --- B
        long_id = s.film("Long")["id"]

        begun = []

        def run_to(at, wait=60):
            """Starts the long film and waits until the job is so far; returns its id."""
            i = s.api("/api/library/queue", {"films": [long_id]})[1]["jobs"][0]
            begun.append(i)
            end = time.time() + wait
            while time.time() < end:
                j = s.job(i)
                if j["status"] == "RUNNING" and j.get("progress", 0) >= at * 100:
                    return i
                if j["status"] == "COMPLETED":
                    return None
                time.sleep(0.05)
            return None
        def caught(at):
            """The same, and once more when a quick machine finished between two looks at it; None = it is always quicker."""
            for _ in range(6):
                i = run_to(at)
                if i:
                    return i
                clear(begun[-1])
            return None

        def clear(i):
            if os.path.exists(fixed):
                os.remove(fixed)
                s.scan()
            act([i], "delete")
        for at in (0.0, 0.1, 0.4, 0.7, 0.9):
            for _ in range(6):
                i = caught(at)
                if not i:
                    break
                step = s.job(i).get("step")
                t = time.time()
                ok = act([i], "cancel") == 1
                ok = s.until(lambda x: not x["jobs"]["RUNNING"], 15) and ok
                took = time.time() - t
                if status(i) != "COMPLETED":
                    break
                # the film got its name in the very moment of the stop: then it has to be complete
                c.check(f"B1 stopped too late at {at:.0%}: the result is complete", os.path.exists(fixed) and set(s.leftovers()) == set(foreign), s.leftovers())
                clear(i)
                i = None
            if not i:
                c.skip(f"B1 stopped at {at:.0%}", "the job is finished before it can be stopped there")
                continue
            c.check(f"B1 stopped at {at:.0%} ({step}): in {took:.1f} s, nothing left, no result", ok and status(i) == "CANCELLED" and took < 5 and set(s.leftovers()) == set(foreign)
                    and not os.path.exists(fixed), (s.job(i), s.leftovers()))
            act([i], "delete")
        c.check("B2 the film is untouched", sha(big) == before)

        # --- C
        i = caught(0.2)
        c.check("C1 pause", act([i], "freeze") == 1)
        time.sleep(1.0)
        x = s.job(i)
        time.sleep(2.0)
        y = s.job(i)
        c.check("C2 nothing moves while it is paused, neither the time", x["paused"] and y["paused"] and x["progress"] == y["progress"] and y["elapsed"] - x["elapsed"] <= 1, (x["progress"], y["progress"], x["elapsed"], y["elapsed"]))
        c.check("C3 a paused job can be stopped", act([i], "cancel") == 1 and s.until(lambda q: not q["jobs"]["RUNNING"], 15) and status(i) == "CANCELLED" and set(s.leftovers()) == set(foreign))
        act([i], "requeue")
        s.until(lambda q: q["jobs"]["RUNNING"], 10)
        time.sleep(1.5)
        act([i], "freeze")
        time.sleep(1.0)
        act([i], "unfreeze")
        s.idle()
        c.check("C4 after going on the film is repaired", status(i) == "COMPLETED" and s.job(i)["outcome"] == "fixed" and os.path.exists(fixed), s.job(i))
        os.remove(fixed)
        act([i], "delete")
        # right now: what runs is set aside and goes on by itself, also when no more jobs are taken
        s.scan()
        i = caught(0.1)
        s.api("/api/settings", {"values": {"intake": False}})
        two = s.api("/api/library/queue", {"films": [s.film("a.mkv")["id"], s.film("b.mkv")["id"]]})[1]["jobs"]
        act([two[1]], "pause")
        was = act(two[::-1], "now")
        s.until(lambda q: s.job(two[0])["status"] == "RUNNING" or s.job(two[0])["status"] == "COMPLETED", 15)
        x = s.job(i)
        s.until(lambda q: s.job(two[0])["status"] == s.job(two[1])["status"] == "COMPLETED", 60)
        time.sleep(1.5)
        y = s.job(i)
        c.check("C5 right now: two jobs go before the running one, which then goes on", was == 2 and x["paused"] and x["aside"] and (y["status"] == "COMPLETED" or not y["paused"] and not y["aside"]), (x, y))
        s.idle()
        c.check("C6 all three are finished", [status(k) for k in [i] + two] == ["COMPLETED"] * 3, [status(k) for k in [i] + two])
        s.api("/api/settings", {"values": {"intake": True}})
        for k in [i] + two:
            out = s.api(f"/api/jobs/{k}")[1].get("out_path")
            if out and os.path.exists(out):
                os.remove(out)
            act([k], "delete")
        s.scan()

        # --- D
        s.scan()
        i = caught(0.3)
        t = time.time()
        code = s.stop()
        took = time.time() - t
        c.check("D1 the container stops within Docker's 10 seconds", took < 9.5 and code in (0, -15), f"{took:.1f} s, code {code}")
        c.check("D2 nothing unfinished stays", set(s.leftovers()) == set(foreign), s.leftovers())
        s.start()
        j = s.job(i)
        c.check("D3 the job goes on by itself, the attempt does not count", j["status"] in ("WAITING", "RUNNING") and j["attempts"] == 0 and j["info"] == "stopped", j)
        s.idle()
        c.check("D4 … and it is finished", s.job(i)["outcome"] == "fixed" and os.path.exists(fixed), s.job(i))
        os.remove(fixed)
        act([i], "delete")

        # --- E
        s.scan()
        i = caught(0.55)
        for n in (1, 2, 3):
            kids = runners(s)
            for k in kids:                                 # a power cut ends everything at once
                subprocess.run(["pkill", "-KILL", "-P", str(k)])
                os.kill(k, signal.SIGKILL)
            s.stop(signal.SIGKILL)
            left = set(s.leftovers()) - set(foreign)
            s.start()
            j = s.until(lambda q: s.job(i)["attempts"] == n, 20) and s.job(i)
            if n == 1:
                c.check("E1 after the kill an unfinished file was there and is gone after the start", any(x.endswith(".part") for x in left) and not (set(x for x in s.leftovers() if x in left and x.endswith(".part"))), left)
            if n < 3:
                c.check(f"E2 outage {n}: the job is tried again", j and j["status"] in ("WAITING", "RUNNING") and j["info"] == "interrupted", j)
                s.until(lambda q: s.job(i)["status"] == "RUNNING" and s.job(i).get("progress", 0) > 5, 40)
        c.check("E3 after the third outage it is an error with the reason", j and j["status"] == "ERROR" and j["reason"], j)
        c.check("E4 unfinished files of other programs stay", all(os.path.exists(p) for p in foreign) and set(s.leftovers()) == set(foreign), s.leftovers())
        c.check("E5 the film is untouched", sha(big) == before)

        # --- F
        act([i], "requeue")
        for _ in range(3):
            if not s.until(lambda q: s.job(i)["status"] == "RUNNING" and s.job(i).get("progress", 0) > 2, 40):
                break
            n = s.job(i)["attempts"]                      # before the kill: the server notices it at once
            for k in runners(s):
                os.kill(k, signal.SIGKILL)
            s.until(lambda q: s.job(i)["attempts"] > n or s.job(i)["status"] == "ERROR", 20)
        time.sleep(0.5)
        c.check("F1 a job that crashed three times is an error, nothing left", status(i) == "ERROR" and s.job(i)["attempts"] == 3 and set(s.leftovers()) == set(foreign), (s.job(i), s.leftovers()))
        act([i], "requeue")
        s.idle()
        c.check("F2 back to the queue: attempts from zero, repaired", s.job(i)["outcome"] == "fixed" and s.job(i)["attempts"] == 0, s.job(i))
        act([i], "delete")
        os.remove(fixed)
        s.scan()
        shutil.copy(foreign[0], fixed)
        i = s.api("/api/library/queue", {"films": [long_id]})[1]["jobs"][0]
        s.idle()
        c.check("F3 a result that exists already: an error at once, the existing file stays", status(i) == "ERROR" and s.job(i)["attempts"] == 1 and os.path.getsize(fixed) == 8, s.job(i))
        os.remove(fixed)
        act([i], "delete")
        i = caught(0.2)
        with open(big, "ab") as fh:
            fh.write(b"\0" * 10)
        s.until(lambda q: s.job(i)["attempts"] >= 1 or s.job(i)["status"] != "RUNNING", 60)
        j = s.job(i)
        c.check("F4 the film changed during the repair: no result", j["attempts"] >= 1 and not os.path.exists(fixed), j)
        act([i], "cancel")
        s.until(lambda q: not q["jobs"]["RUNNING"])
        act([i], "delete")
        shutil.copy(long, big)
        s.api("/api/settings", {"values": {"intake": False}})
        i = s.api("/api/library/queue", {"films": [s.film("a.mkv")["id"]]})[1]["jobs"][0]
        os.rename(os.path.join(films, "a.mkv"), os.path.join(s.dir, "a.mkv"))
        s.api("/api/settings", {"values": {"intake": True}})
        s.idle()
        c.check("F5 a film that vanished: an error at once", status(i) == "ERROR" and s.job(i)["attempts"] == 1, s.job(i))
        act([i], "delete")

        s.api("/api/settings", {"values": {"intake": False}})
        i = s.api("/api/library/queue", {"films": [s.film("c.mkv")["id"]]})[1]["jobs"][0]
        os.rename(films, os.path.join(s.dir, "drive"))     # the drive fell off: Docker leaves an empty folder
        os.makedirs(films)
        s.api("/api/settings", {"values": {"intake": True}})
        x = s.until(lambda q: s.job(i)["info"] == "folder_away", 10)
        c.check("F6 a folder that is not connected: its jobs wait, they do not fail", x and status(i) == "WAITING" and s.job(i)["attempts"] == 0, s.job(i))
        os.rmdir(films)
        os.rename(os.path.join(s.dir, "drive"), films)
        s.idle()
        c.check("F7 … and go on when it is back", s.job(i)["outcome"] == "fixed", s.job(i))
        s.scan(again=True)
        copy = os.path.join(films, "c.fixed.mkv")
        c.check("F8 a repaired film stays repaired while its copy lies next to it", s.film("c.mkv")["state"] == "done" and s.film("c.fixed.mkv")["state"] == "ok", s.film("c.mkv"))
        os.remove(copy)
        s.scan()
        c.check("F9 the copy was deleted: the film is offered again", s.film("c.mkv")["state"] == "fix", s.film("c.mkv"))

        # --- G
        b = os.path.join(films, "b.mkv")
        os.chmod(b, 0o640)
        root = hasattr(os, "geteuid") and os.geteuid() == 0
        if root:
            os.chown(b, 1026, 100)
        i = s.api("/api/library/queue", {"films": [s.film("b.mkv")["id"]], "in_place": True})[1]["jobs"][0]
        s.idle()
        st = os.stat(b)
        c.check("G1 a replaced film keeps its owner and rights", s.job(i)["outcome"] == "fixed" and st.st_mode & 0o777 == 0o640 and (not root or (st.st_uid, st.st_gid) == (1026, 100)), (oct(st.st_mode), st.st_uid))
        c.check("G2 the list shows what is really in the film now", s.film("b.mkv")["state"] == "done" and s.film("b.mkv")["size"] == st.st_size, s.film("b.mkv"))
        s.stop()
        con = sqlite3.connect(os.path.join(s.data, "trackforge.db"))
        con.execute("UPDATE jobs SET status='RUNNING', finished=0, outcome='', out_path='', placing=? WHERE id=?",
                    (f'{{"part": "{films}/_tf_tmp_aaaaaaaa.part", "out": "{b}", "size": {st.st_size}}}', i))
        con.commit()
        con.close()
        s.start()
        ok = s.until(lambda q: s.job(i)["status"] == "COMPLETED", 20)
        c.check("G3 power cut right after the film was replaced: the job is finished, the film is not repaired twice", ok and s.job(i)["outcome"] == "fixed" and s.job(i)["attempts"] == 0 and os.stat(b).st_mtime_ns == st.st_mtime_ns, s.job(i))
        again = os.path.join(films, "Again.mkv")
        shutil.copy(os.path.join(gap, "library.mkv"), again)
        s.scan(again=True)
        s.api("/api/settings", {"values": {"intake": False}})
        i = s.api("/api/library/queue", {"films": [s.film("Again.mkv")["id"]], "in_place": True})[1]["jobs"][0]
        s.stop()
        st = os.stat(again)
        con = sqlite3.connect(os.path.join(s.data, "trackforge.db"))
        con.execute("UPDATE jobs SET status='RUNNING', placing=? WHERE id=?",
                    (json.dumps({"part": f"{films}/_tf_tmp_bbbbbbbb.part", "out": again, "size": st.st_size, "was": [st.st_size, st.st_mtime_ns, st.st_ino]}), i))
        con.commit()
        con.close()
        s.start()
        s.ready()
        j = s.job(i)
        s.api("/api/settings", {"values": {"intake": True}})
        s.idle()
        c.check("G3b power cut right before the film was replaced, the sizes are the same by chance: the job is not taken for finished", j["status"] == "WAITING" and j["info"] == "interrupted"
                and s.job(i)["outcome"] == "fixed" and os.stat(again).st_ino != st.st_ino, (j, s.job(i)["outcome"]))
        os.remove(again)
        s.api("/api/settings", {"values": {"slots": 2}})
        shutil.copy(long, os.path.join(films, "Long 2.mkv"))
        s.scan(again=True)
        r = s.api("/api/library/queue", {"films": [f["id"] for f in s.films() if f["name"].startswith("Long")]})[1]["jobs"]
        two = s.until(lambda q: q["jobs"]["RUNNING"] == 2, 15)
        s.idle()
        c.check("G4 two jobs at once, both repaired", two and [s.job(i)["outcome"] for i in r] == ["fixed", "fixed"], [s.job(i)["outcome"] for i in r])
        c.check("G5 nothing left at the end", set(s.leftovers()) == set(foreign), s.leftovers())

        # --- H: one film in two jobs, and a film that changed since its tracks were chosen
        s.api("/api/settings", {"values": {"intake": False}})
        twice = os.path.join(films, "Twice.mkv")
        for n in ("Twice.mkv", "Other.mkv"):
            shutil.copy(long, os.path.join(films, n))
        s.scan(again=True)
        d = s.pair(twice)[1]["id"]
        s.measured([d])
        s.api(f"/api/dubs/{d}", {"opts": {"in_place": True}})
        one = s.api("/api/library/queue", {"films": [s.film("Twice.mkv")["id"]], "in_place": True})[1]["jobs"][0]
        s.api("/api/dubs/action", {"ids": [d], "action": "queue"})
        two = next(j["id"] for j in s.jobs() if j["dub_id"] == d)
        three = s.api("/api/library/queue", {"films": [s.film("Other.mkv")["id"]]})[1]["jobs"][0]
        s.api("/api/settings", {"values": {"intake": True}})
        seen = []

        def look(q):
            st = {i: s.job(i) for i in (one, two, three)}
            seen.append(({i for i, j in st.items() if j["status"] == "RUNNING"}, st[two]["info"]))
            return not q["jobs"]["RUNNING"] and not q["jobs"]["WAITING"]
        s.until(look, 240)
        c.check("H1 two jobs that write one film never run at the same time, the second one says what it waits for; another film runs beside",
                not [r for r, _i in seen if {one, two} <= r] and ({one, three}, "same_film") in seen, [x for i, x in enumerate(seen) if not i or x != seen[i - 1]])
        c.check("H2 both are done: a repaired film has the same tracks, the job that chose them before goes on", [s.job(i)["outcome"] for i in (one, two, three)] == ["fixed"] * 3,
                [(s.job(i)["outcome"], s.job(i)["reason"]) for i in (one, two, three)])
        s.api("/api/settings", {"values": {"intake": False}})
        now = tuple(s.api("/api/jobs/action", {"ids": [two], "action": "delete"})[1].values())
        d = s.pair(twice)[1].get("id") or d
        s.api("/api/dubs/action", {"ids": [d], "action": "read"})
        s.measured([d])
        s.api(f"/api/dubs/{d}", {"opts": {"in_place": True}})
        s.api("/api/dubs/action", {"ids": [d], "action": "queue"})
        two = next(j["id"] for j in s.jobs() if j["dub_id"] == d and j["status"] == "WAITING")
        cut = os.path.join(a.work, "t26_cut.mkv")
        subprocess.run([media_tool("mkvmerge"), "-q", "-o", cut, "--audio-tracks", "!1", twice], check=False, env=media_env())
        os.replace(cut, twice)
        was = sha(twice)
        s.api("/api/settings", {"values": {"intake": True}})
        s.idle()
        c.check("H3 a track is gone since the tracks were chosen: an error, the film is not touched", s.job(two)["status"] == "ERROR" and "changed since it was read" in s.job(two)["reason"] and sha(twice) == was,
                (s.job(two)["status"], s.job(two)["reason"], now))
        s.stop()
    finally:
        s.stop()
    header(a, c)
    return c.done()


def header(a, c):
    """A header that is being written into a finished film when the job or the server is stopped (a disk that wakes up needs its time)."""
    slow, real = os.path.join(a.work, "t26_slow"), shutil.which("mkvpropedit")
    shutil.rmtree(slow, ignore_errors=True)
    os.makedirs(slow)
    with open(os.path.join(slow, "mkvpropedit"), "w", encoding="utf-8") as fh:
        fh.write(f"#!/bin/sh\ncase \"$*\" in *.mkv*) touch {slow}/began; sleep 11;; esac\n{real} \"$@\"\nr=$?\ntouch {slow}/ended\nexit $r\n")
    os.chmod(os.path.join(slow, "mkvpropedit"), 0o755)
    keep = {k: os.environ.get(k) for k in ("PATH", "TRACKFORGE_TOOLS_DIR", "TRACKFORGE_NO_DOWNLOAD")}
    os.environ.update(PATH=slow + os.pathsep + keep["PATH"], TRACKFORGE_TOOLS_DIR=os.path.join(slow, "none"), TRACKFORGE_NO_DOWNLOAD="1")
    s = Server(a.work, "t26h")
    film = os.path.join(s.media, "Filmy", "Junk.mkv")
    os.makedirs(os.path.dirname(film))
    junk = os.path.join(ensure_clean_media(a.work), "junk.mkv")
    marks = lambda: tuple(os.path.exists(os.path.join(slow, x)) for x in ("began", "ended"))      # noqa: E731
    try:
        s.start()
        s.ready()
        for how in ("stop", "cancel"):
            shutil.copy(junk, film)
            for x in ("began", "ended"):
                if os.path.exists(os.path.join(slow, x)):
                    os.remove(os.path.join(slow, x))
            s.scan(again=True)
            i = s.api("/api/library/queue", {"films": [s.film("Junk.mkv")["id"]], "in_place": True, "fixes": ["clean"]})[1]["jobs"][0]
            s.until(lambda q: marks()[0], 30)
            time.sleep(0.5)
            t0, was = time.time(), marks()
            if how == "stop":
                code = s.stop(wait=60)
            else:
                s.api("/api/jobs/action", {"ids": [i], "action": "cancel"})
                s.until(lambda q: not q["jobs"]["RUNNING"], 60)
                code = 0
            took = time.time() - t0
            title = json.loads(subprocess.run([media_tool("mkvmerge"), "-J", film], capture_output=True, env=media_env()).stdout)["container"]["properties"].get("title")
            c.check(f"H4 {how} while a header is being written into the film: it is written to its end ({took:.0f} s), the film can be read", was == (True, False) and marks() == (True, True) and 8 < took < 30
                    and code in (0, -15) and not title and not s.leftovers(), (was, marks(), took, code, title))
            if how == "stop":
                s.start()
                s.ready()
                s.idle(60)
                j = s.job(i)
                c.check("H5 after the start the job is done and no attempt was counted", j["status"] == "COMPLETED" and j["attempts"] == 0, [j[k] for k in ("status", "attempts", "outcome", "info")])
    finally:
        s.stop()
        for k, v in keep.items():
            os.environ.pop(k) if v is None else os.environ.__setitem__(k, v)


if __name__ == "__main__":
    raise SystemExit(main())
