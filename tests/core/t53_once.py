"""t53 – a film is written only when it has to be, and only once (0.36.0-dev.9).

A  a film that gets new AC-3 tracks: they are made before it is put together – the same tracks, names, order and sound as when they were
   added to the finished film, but the film is written once
B  repairs of a finished film: the first step that changes something writes the copy straight from the film; nothing to do = nothing is written
C  a film with another name on the disk (a hard link, a seeded torrent): a change of the header never reaches the other name"""
import copy
import hashlib
import os
import shutil
import subprocess

import numpy as np

from t30_upkeep import make as film_with_everything
from tfcheck import Checker, args, ensure_clean_media, ensure_subs_media, media_env, media_tool, one_path

from trackforge_core import Ctx, clean, finish, mux, tags, upkeep
from trackforge_core.context import Cancelled
from trackforge_core.mux import DUB, GOOD, Flags, Item, Job
from trackforge_core.probe import mkvmerge_info, probe_tracks


class Seen(Ctx):
    """Keeps the commands; films(): how many times mkvmerge (or a plain copy) wrote a whole film."""

    def __init__(self, **kw):
        super().__init__(on_event=lambda e: self.events_.append(e["code"]), **kw)
        self.commands, self.events_ = [], []

    def run(self, cmd, *a, **k):
        self.commands.append([str(x) for x in cmd])
        return super().run(cmd, *a, **k)

    def films(self, folder):
        made = [c for c in self.commands if "mkvmerge" in os.path.basename(c[0]) and "-o" in c and one_path(os.path.dirname(c[c.index("-o") + 1])) == one_path(folder)]
        return len(made) + self.events_.count("work.copy")


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def sounds(d):
    """A picture and tracks of noise in bursts: where they are in a film can be measured to a sample."""
    p = lambda n: os.path.join(d, n)     # noqa: E731
    if os.path.exists(p("dub.mkv")):
        return
    os.makedirs(d, exist_ok=True)
    ff = [media_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i"]

    def run(cmd):
        subprocess.run(cmd, check=True, env=media_env())
    run(ff + ["testsrc=size=160x90:rate=24", "-t", "60", "-c:v", "libx264", "-preset", "ultrafast", p("v.mkv")])
    for name, seed, dur, layout, codec in (("en.flac", 1, 60, "5.1", "flac"), ("talk.flac", 2, 60, "stereo", "flac"), ("cz.flac", 3, 62, "5.1", "flac"), ("sk.flac", 4, 62, "stereo", "flac"),
                                           ("cz.ac3", 3, 62, "stereo", "ac3")):
        run(ff + [f"anoisesrc=d={dur}:r=48000:a=0.3:seed={seed}", "-af", f"volume='0.2+0.8*lt(mod(t,1.7),0.3)':eval=frame,aformat=channel_layouts={layout}", "-c:a", codec, p(name)])
    mk = ["mkvmerge", "-q", "-o"]
    subprocess.run(mk + [p("good.mkv"), p("v.mkv"), "--language", "0:eng", "--track-name", "0:Main", p("en.flac"), "--language", "0:eng", p("talk.flac")], check=True)
    subprocess.run(mk + [p("late.mkv"), p("v.mkv"), "--language", "0:eng", "--sync", "0:1300", p("en.flac")], check=True)
    subprocess.run(mk + [p("dub.mkv"), p("v.mkv"), "--language", "0:cze", "--track-name", "0:CZ", p("cz.flac"), "--language", "0:slo", p("sk.flac"), "--language", "0:cze", p("cz.ac3")], check=True)


def pcm(path, n):
    r = subprocess.run(["ffmpeg", "-v", "error", "-copyts", "-i", path, "-map", f"0:a:{n}", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "48000", "-f", "f32le", "-"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.float32)


def tracks_of(path):
    keys = ("language", "track_name", "default_track", "flag_commentary", "flag_visual_impaired", "audio_channels")
    return [(t["type"], t["codec"], *(t["properties"].get(k) for k in keys)) for t in mkvmerge_info(Ctx(), path)["tracks"]]


def apart(a, b):
    """(ms one sound is behind the other one, how alike they are)"""
    n = min(len(a), len(b)) - 4000
    x, best = a[2000:n].astype(float), (0, -1.0)
    for lag in range(-96, 97, 4):
        y = b[2000 + lag:n + lag].astype(float)
        r = float((x * y).sum() / np.sqrt((x * x).sum() * (y * y).sum()))
        best = max(best, (lag, r), key=lambda v: v[1])
    return best[0] / 48, best[1]


def main():
    a = args(__doc__)
    c = Checker("t53_once")
    d, w = os.path.join(a.work, "once"), os.path.join(a.work, "t53")
    shutil.rmtree(w, ignore_errors=True)
    os.makedirs(w)
    sounds(d)
    p = lambda n: os.path.join(d, n)     # noqa: E731
    good, late, dub = (probe_tracks(Ctx(), p(n))["audio"] for n in ("good.mkv", "late.mkv", "dub.mkv"))

    # --- A
    def item(src, t, path=None, delay=None, extra=0, name=None, **flags):
        return Item(src, "audio", t, Flags(name=t["title_raw"] if name is None else name, **flags), path, delay, extra)
    ac3, e2 = finish.Finish(fallback="ac3_640"), finish.Finish(ac3={"codec": "eac3", "rate2": "192k", "channels": 2})
    cases = [
        ("the original from the good film", [item(DUB, dub[2], default=True), item(GOOD, good[0])], dict(delay_ms=340), ac3, 1, "good.mkv"),
        ("the dub moved back, a commentary gets none", [item(DUB, dub[0], default=True), item(GOOD, good[0]), item(GOOD, good[1], name="Director", comment=True)], dict(delay_ms=-1234), ac3, 2, "good.mkv"),
        ("the dub begins a second and a half later", [item(DUB, dub[0], default=True), item(GOOD, good[0])], dict(delay_ms=1500), ac3, 2, "good.mkv"),
        ("the original begins late", [item(DUB, dub[0], default=True), item(GOOD, late[0])], dict(delay_ms=40), ac3, 2, "late.mkv"),
        ("two dubs, one with an offset of its own", [item(DUB, dub[0], default=True), item(DUB, dub[1], extra=77), item(GOOD, good[0])], dict(delay_ms=-310), ac3, 3, "good.mkv"),
        ("the dub gets another speed, so it is AC-3 already", [item(DUB, dub[0], default=True), item(GOOD, good[0])], dict(delay_ms=100, tempo=0.999, stretch=True), ac3, 1, "good.mkv"),
        ("a separate file with a delay", [item(DUB, dict(dub[0], idx="x1", mkv_id=0), path=p("cz.flac"), delay=250, default=True), item(GOOD, good[0])], dict(dub=None), ac3, 2, "good.mkv"),
        ("E-AC-3 in stereo", [item(DUB, dub[0], default=True), item(GOOD, good[0])], dict(delay_ms=340), e2, 2, "good.mkv"),
    ]
    for n, (label, items, more, opt, new, base) in enumerate(cases, 1):
        got = {}
        for first in (False, True):
            ctx, out = Seen(temp_dir=w), os.path.join(w, f"{'once' if first else 'twice'}.mkv")
            job = Job(**{"good": p(base), "out": out, "items": copy.deepcopy(items), "video_ids": [0], "dub": p("dub.mkv"), **more})
            added = finish.ahead(ctx, job, opt, w) if first else []
            mux.run(ctx, job)
            r = finish.run(ctx, out, opt, expected_duration=60.0, added=added)
            got[first] = ctx.films(w), r.to_dict(), tracks_of(out), [pcm(out, k) for k in range(sum(t[0] == "audio" for t in tracks_of(out)))]
        two, one = got[False], got[True]
        gap = [apart(x, y) for x, y in zip(two[3], one[3])]
        c.check(f"A{n} {label}: written once instead of twice, the same {new} new track(s), nothing moved", (two[0], one[0]) == (2, 1) and two[1] == one[1] and two[2] == one[2]
                and len(one[1]["done"][0]["added"]) == new and all(ms == 0 and r > 0.94 for ms, r in gap), f"{two[0]} → {one[0]} {two[1]['done']} {one[1]['done']} {two[2]} {one[2]} {gap}"[:600])
    ctx, job = Seen(temp_dir=w), Job(good=p("good.mkv"), out="", items=[item(GOOD, good[0])], video_ids=[0])
    chosen = finish.Finish(ac3={"codec": "ac3", "tracks": [1]})
    c.check("A9 tracks chosen by a person are numbers of a finished film: left for later", finish.ahead(ctx, job, chosen, w) == [] and len(job.items) == 1 and not ctx.commands)

    # --- B
    clean_d, subs_d, whole = ensure_clean_media(a.work), ensure_subs_media(a.work), film_with_everything(a.work)
    part = os.path.join(w, "_up_tmp_00000000.part")

    def repair(src, opt, **kw):
        if os.path.exists(part):
            os.remove(part)
        ctx, before = Seen(temp_dir=w, **kw), sha(src)
        r = upkeep.run(ctx, src, part, opt)
        return r, ctx.films(w), sha(src) == before, os.path.exists(part)
    F = finish.Finish
    for n, (label, src, opt, films) in enumerate((
            ("AC-3", whole, F(fallback="ac3_640"), 1), ("subtitles stored twice", whole, F(ass=True, empty=True, dedup=True), 1), ("ASS → SRT", os.path.join(subs_d, "ass.mkv"), F(ass=True), 1),
            ("empty subtitles", os.path.join(subs_d, "empty.mkv"), F(empty=True), 1), ("forced captions", os.path.join(subs_d, "pgs.mkv"), F(forced="cze"), 1),
            ("another order", os.path.join(clean_d, "junk.mkv"), F(style=True, order=["cze", "orig"]), 1), ("a cover stored as video", os.path.join(clean_d, "picture.mkv"), F(clean=True), 1),
            ("only the header, into a copy", os.path.join(clean_d, "junk.mkv"), F(clean=True), 1), ("two steps", whole, F(fallback="ac3_640", dedup=True), 2)), 1):
        r, made, same, left = repair(src, opt)
        c.check(f"B{n} {label}: the film is written {films}×, the original is as it was", r.changed and not r.problem and made == films and same and left, f"{made} {r.to_dict()}"[:400])
    r, made, same, left = repair(os.path.join(clean_d, "clean.mkv"), F(fallback="ac3_640", ass=True, empty=True, dedup=True, clean=True, style=True, names="distinct"))
    c.check("B10 nothing to do: nothing is written at all", not r.changed and not r.problem and made == 0 and same and not left, f"{made} {r.to_dict()}"[:400])
    stop = {"n": 0}

    def later():
        stop["n"] += 1
        return stop["n"] > 12
    try:
        repair(whole, F(fallback="ac3_640", dedup=True), cancel=later)
        c.check("B11 stopped in the middle", False, "not stopped")
    except Cancelled:
        c.check("B11 stopped in the middle: no unfinished files but the copy of the caller", [x for x in os.listdir(w) if x.endswith(".part") and x != os.path.basename(part)] == [])

    # --- C
    what = {"clean": lambda ctx, f: clean.clean(ctx, f), "style": lambda ctx, f: clean.apply_style(ctx, f, clean.Style(names="drop", clear_title=True)),
            "mark": lambda ctx, f: clean.mark(ctx, f, [{"idx": 1, "role": "comment"}]), "tags": lambda ctx, f: tags.write_global(ctx, f, []),
            "repair of a film in its place": lambda ctx, f: upkeep.run(ctx, f, f, F(clean=True))}
    junk = os.path.join(clean_d, "junk.mkv")
    for n, (label, do) in enumerate(what.items(), 1):
        film, other = os.path.join(w, f"film{n}.mkv"), os.path.join(w, f"torrent{n}.mkv")
        shutil.copy(junk, film)
        os.link(film, other)
        before = sha(other)
        do(Seen(temp_dir=w), film)
        alone = os.path.join(w, f"alone{n}.mkv")
        shutil.copy(junk, alone)
        ino = os.stat(alone).st_ino
        ctx = Seen(temp_dir=w)
        do(ctx, alone)
        c.check(f"C{n} {label}: the film is changed, its other name is not; a film without one is changed in its place", sha(other) == before and sha(film) != before and os.stat(other).st_nlink == 1
                and os.stat(alone).st_ino == ino and "work.copy" not in ctx.events_ and [x for x in os.listdir(w) if x.startswith("_own")] == [])
    film, other = os.path.join(w, "film0.mkv"), os.path.join(w, "torrent0.mkv")
    shutil.copy(junk, film)
    os.link(film, other)
    before = sha(other)
    try:
        clean.clean(Seen(temp_dir=w, cancel=lambda: os.path.exists(film) and any(x.startswith("_own") for x in os.listdir(w))), film)
        c.check("C6 stopped while it gets its own copy", False, "not stopped")
    except Cancelled:
        c.check("C6 stopped while it gets its own copy: both names are as they were, nothing is left behind", sha(film) == sha(other) == before and os.stat(film).st_nlink == 2
                and [x for x in os.listdir(w) if x.startswith("_own")] == [])
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
