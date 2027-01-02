"""t17 – gap at the start of an audio track (0.35.0-dev.7, Plex): a track delayed by more than 0.5 s is filled with silence.

A  putting the film together: every codec, moved by +21 s and over the limit; the sound keeps its place, AC-3 and E-AC-3
   packets stay the same bit by bit, FLAC and PCM sample by sample
B  the Plex case itself: segments of the picture written before the first sound (DASH, 1 s, window of 5)
C  finished films: scan, repair into a copy and in place, fallback tracks that lost their delay
D  what goes wrong: damaged silence, cancellation, command line
E  0.35.0-dev.8: the film is read once, progress, unfinished files are not .mkv, silence in the placement of the channels
F  0.35.0-dev.12: HB Cluster repairs the start of the audio in its workers, which have no numpy – the core from a .zip, numpy
   forbidden, only FFmpeg, FFprobe and mkvmerge; the result must be the same as with numpy
G  0.36.0-dev.1: the result into a given file, late originals with nothing left to do"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

import t14_mux as t14
from tfcheck import REPO, Checker, args, cli, denied, ensure_gap_media, media_env, one_path

from trackforge_core import gap, mux
from trackforge_core.context import Cancelled, Ctx, ToolError
from trackforge_core.probe import probe_tracks

EXACT = 0.012                 # s; the AC-3 encoder adds 5.3 ms

# Runs in a Python of its own: the core from argv[1] with numpy forbidden, files as {name: [path, keywords of fix_file]}
NO_NUMPY = r"""
import json, sys

class Forbidden:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ("numpy", "scipy"):
            raise ImportError(name + " is forbidden in this test")

sys.meta_path.insert(0, Forbidden())
sys.path.insert(0, sys.argv[1])
from trackforge_core import Ctx, Tools, gap
import trackforge_core.dts, trackforge_core.mux, trackforge_core.probe, trackforge_core.tags
tools = Tools.find(mkvextract="/not/here", mkvpropedit="/not/here")
out = {}
for name, (path, kw) in json.loads(sys.argv[2]).items():
    before = [s.first_ms for s in gap.starts(Ctx(tools=tools), path)]
    r = gap.fix_file(Ctx(tools=tools), path, in_place=True, **kw)
    out[name] = {"before": before, "after": [s.first_ms for s in gap.starts(Ctx(tools=tools), path)], **r.to_dict()}
lost = gap.scan_file(Ctx(tools=tools), path)
print(json.dumps({"files": out, "scan": lost.to_dict(), "core": gap.__file__, "numpy": "numpy" in sys.modules}))
"""


def first(path, idx):
    return gap.first_packet(Ctx(), path, idx)[0]


def pk(path, idx, tmp):
    return gap._packets(Ctx(), path, [idx], tmp)[idx]


def md5_pcm(path, idx, delay=0):
    """Samples on the timeline of the file, with silence in front."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-copyts", "-i", path, "-map", f"0:{idx}", "-af", "aresample=async=1:first_pts=0"
                        + (f",adelay={delay}:all=1" if delay else ""), "-c:a", "pcm_s32le", "-f", "md5", "-"], capture_output=True, text=True)
    return r.stdout.strip()


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def layouts(path, idx):
    """Every placement of the channels that occurs in the decoded track."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", str(idx), "-show_entries", "frame=channel_layout", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    return sorted({x.strip(", ") for x in r.stdout.split() if x.strip(", ")})


def packets_of(path):
    """Every packet of a film with its time (picture, sound, subtitles)."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-copyts", "-i", path, "-map", "0:v?", "-map", "0:a?", "-map", "0:s?", "-c", "copy", "-f", "framemd5", "-"],
                       capture_output=True, text=True)
    return [x for x in r.stdout.splitlines() if not x.startswith("#")]


def core_zip(path):
    """The core as HB Cluster will carry it: a fixed copy in one .zip."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, _dirs, files in os.walk(os.path.join(REPO, "trackforge_core")):
            for f in files:
                if f.endswith(".py"):
                    p = os.path.join(folder, f)
                    z.write(p, os.path.relpath(p, REPO))
    return path


class Watched(Ctx):
    """Keeps the commands. fail: a command with this argument ends with an error."""

    def __init__(self, fail=None, **kw):
        self.cmds, self.fail = [], fail
        super().__init__(**kw)

    def _see(self, cmd):
        self.cmds.append([str(x) for x in cmd])
        return self.fail and self.fail in self.cmds[-1]

    def run(self, cmd, **kw):
        if self._see(cmd):
            raise ToolError(1, "test")
        return super().run(cmd, **kw)

    def run_raw(self, cmd, **kw):
        return (1, b"", b"test") if self._see(cmd) else super().run_raw(cmd, **kw)

    def whole_reads(self, path):
        """Commands that read the film from the start to the end."""
        return [c for c in self.cmds if path in c and (os.path.basename(c[0]).startswith("mkvmerge") and "-o" in c or os.path.basename(c[0]).startswith("ffmpeg"))]


def segments_before_sound(path, idx, work):
    """DASH like Plex (segments of 1 s, window of 5): video segments opened before the first audio one."""
    d = os.path.join(work, "dash")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    ff = shutil.which("ffmpeg", path=media_env().get("PATH")) or "ffmpeg"
    r = subprocess.run([ff, "-v", "verbose", "-i", path, "-map", "0:v:0", "-map", f"0:{idx}", "-c:v", "copy", "-c:a", "aac", "-ac", "2",
                        "-t", "40", "-f", "dash", "-seg_duration", "1", "-window_size", "5", "-extra_window_size", "0", "m.mpd"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=d)
    n = 0
    for s in re.findall(r"Opening '[^']*chunk-stream(\d)-\d+", r.stderr):
        if s == "1":
            return n
        n += 1
    return None


def main():
    a = args(__doc__)
    c = Checker("t17_gap")
    d = ensure_gap_media(a.work)
    m = lambda n: os.path.join(d, n)  # noqa: E731
    outd = os.path.join(a.work, "t17")
    shutil.rmtree(outd, ignore_errors=True)
    os.makedirs(outd)
    tg = probe_tracks(Ctx(), m("good.mkv"))
    good = mux.Item(0, "audio", tg["audio"][0])

    def put(name, delay, tempo=1.0, extra=(), kind="dub", **kw):
        dub = m(f"{kind}_{name}.mkv")
        out = os.path.join(outd, f"{name}_{delay}_{tempo}.mkv" if kind == "dub" else f"{kind}_{name}_{delay}.mkv")
        tb = probe_tracks(Ctx(), dub)
        ctx = Ctx(collect=True)
        mux.run(ctx, mux.Job(good=m("good.mkv"), dub=dub, out=out, video_ids=tg["mkv_v"], delay_ms=delay, tempo=tempo, stretch=tempo != 1.0,
                             items=[good, mux.Item(1, "audio", tb["audio"][0], mux.Flags(default=True, name="Dabing"))] + list(extra), **kw))
        return out, ctx.events, tb["audio"][0]

    # ---------------------------------------------------------------- A
    for name in ("ac3", "eac3", "eac3_st"):
        for delay in (21017, 501):
            out, ev, _t = put(name, delay)
            src, new = pk(m(f"dub_{name}.mkv"), 1, outd), pk(out, 2, outd)
            n = len(new) - len(src)
            off = max(abs(y[0] - x[0] - delay) for x, y in zip(src, new[n:]))
            c.check(f"A {name} +{delay} ms: from {new[0][0]} ms, {n} silent frames, the film bit by bit the same, time ±{off} ms",
                    new[0][0] <= 32 and n == delay // 32 and [x[1:] for x in new[n:]] == [x[1:] for x in src] and off <= 2
                    and not any(e["code"] == "gap.join_failed" for e in ev), str(ev)[-500:])
    for name in ("ac3", "flac"):
        out, ev, _t = put(name, 500)
        c.check(f"A {name} +500 ms: stays an ordinary delay", first(out, 2) == 500 and not any(e["code"].startswith("gap.") for e in ev))
        out, ev, _t = put(name, -1500)
        c.check(f"A {name} −1500 ms: from the start, nothing filled", first(out, 2) < 100 and near(t14.onset(out, 2), 3.5, 0.1)
                and not any(e["code"].startswith("gap.") for e in ev), str(first(out, 2)))
    for name in ("flac", "pcm"):
        out, ev, t = put(name, 21017)
        c.check(f"A {name} +21017 ms: from the start, sample by sample the same", first(out, 2) == 0
                and md5_pcm(out, 2) == md5_pcm(m(f"dub_{name}.mkv"), 1, 21017), f"{first(out, 2)}")
    for name, want in (("aac", "aac"), ("mp3", "ac3")):
        out, ev, _t = put(name, 21017)
        on, src = t14.onset(out, 2), t14.onset(m(f"dub_{name}.mkv"), 1)
        c.check(f"A {name} +21017 ms: encoded as {want}, from the start, the sound at its place ({(on - src - 21.017) * 1000:+.1f} ms)",
                first(out, 2) <= 32 and near(on, src + 21.017) and probe_tracks(Ctx(), out)["audio"][1]["codec"] == want, f"{on} {src}")
    for name in ("dts", "truehd"):
        out, ev, t = put(name, 21017)
        au = probe_tracks(Ctx(), out)["audio"]
        same = [x[1:] for x in pk(out, 2, outd)] == [x[1:] for x in pk(m(f"dub_{name}.mkv"), 1, outd)]
        c.check(f"A {name} +21017 ms: the original untouched with its delay, AC-3 from zero next to it", len(au) == 3 and same
                and first(out, 2) == 21017 and au[2]["codec"] == "ac3" and first(out, 3) == 0 and near(t14.onset(out, 3), 21.017 + t14.onset(m(f"dub_{name}.mkv"), 1))
                and au[2]["lang_raw"] == "cze" and not au[2]["is_default"], f"{au} {first(out, 3)}")
    for name in ("ac3", "mp3", "flac", "dts"):            # the dub begins 3 s late by itself
        src = t14.onset(m(f"late_{name}.mkv"), 1)
        for delay in (-800, 434, 10000):
            out, ev, _t = put(name, delay, kind="late")
            i = 3 if name == "dts" else 2
            on = t14.onset(out, i)
            c.check(f"A {name} that begins 3 s late by itself, moved by {delay:+d} ms: from the start, the sound at its place",
                    first(out, i) <= 32 and near(on, src + delay / 1000) and not any(e["code"] == "gap.join_failed" for e in ev), f"{first(out, i)} {on} {src}")
        if name == "flac":
            r = subprocess.run(["ffmpeg", "-v", "error", "-copyts", "-i", m("late_flac.mkv"), "-map", "0:1", "-af",
                                "aresample=async=1:first_pts=0,atrim=start_sample=38400,asetpts=PTS-STARTPTS", "-c:a", "pcm_s32le", "-f", "md5", "-"],
                               capture_output=True, text=True)
            c.check("A flac shortened by 0.8 s: sample by sample the same", r.stdout.strip() == md5_pcm(os.path.join(outd, "late_flac_-800.mkv"), 2))
    tb = probe_tracks(Ctx(), m("dub_ac3.mkv"))["audio"][0]
    out, ev, _t = put("dts", 21017, extra=[mux.Item(1, "audio", dict(tb), mux.Flags(), m("cz_ac3.ac3"), 21017)])
    au = probe_tracks(Ctx(), out)["audio"]
    c.check("A dts with an AC-3 of the same language: no second AC-3; the external AC-3 is filled too",
            [x["codec"] for x in au] == ["ac3", "dts", "ac3"] and first(out, 3) <= 32 and near(t14.onset(out, 3), 26.017), str(au))
    out, ev, _t = put("eac3", 8000, 24 / 25)
    c.check("A stretched dub +8 s: silence comes with the encoding", first(out, 2) == 0 and near(t14.onset(out, 2), 8 + 5 * 25 / 24, 0.03),
            f"{first(out, 2)} {t14.onset(out, 2)}")
    out, ev, _t = put("eac3", 21017, trim_to=50.0)
    c.check("A trimmed at the end of the picture", first(out, 2) <= 32 and near(t14.onset(out, 2), 26.017), str(first(out, 2)))
    out, ev, _t = put("pcm", 21017, trim_to=50.0)
    c.check("A PCM stays PCM (FLAC could not be trimmed)", first(out, 2) == 0 and probe_tracks(Ctx(), out)["audio"][1]["codec"].startswith("pcm"))
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "1", "-show_entries", "stream=start_time", "-of", "json", m("library_dts.mkv")],
                       capture_output=True, text=True)
    c.info(f"start_time of a track with a gap of 8 s by FFprobe: {json.loads(r.stdout)['streams'][0].get('start_time')} (first packet {first(m('library_dts.mkv'), 1)} ms)")

    # ---------------------------------------------------------------- B
    before, after = segments_before_sound(m("library.mkv"), 2, outd), segments_before_sound(os.path.join(outd, "eac3_21017_1.0.mkv"), 2, outd)
    normal = segments_before_sound(m("good.mkv"), 1, outd)
    c.check(f"B Plex: a gap of 21 s = {before} video segments before the first sound (the window has 5), filled = {after}, a "
            f"track that always began at zero = {normal}", before is not None and before > 5 and after is not None and after <= 1)

    # ---------------------------------------------------------------- C
    lib = os.path.join(outd, "library")
    os.makedirs(lib)
    for n in ("library.mkv", "library_dts.mkv", "library_lost.mkv", "library_other.mkv", "good.mkv"):
        shutil.copy(m(n), lib)
    p = lambda n: os.path.join(lib, n)  # noqa: E731
    sums = {n: sha(p(n)) for n in os.listdir(lib)}
    rep = gap.scan(Ctx(), [lib])
    by = {os.path.basename(f.path): f for f in rep["files"]}
    c.check("C1 scan: tracks with a gap", {n: [(s.idx, s.first_ms, s.method) for s in f.gaps] for n, f in by.items()} == {
        "good.mkv": [], "library.mkv": [(2, 21007, "join"), (3, 9001, "join"), (4, 6000, "encode")], "library_dts.mkv": [(1, 8000, "keep")],
        "library_lost.mkv": [(1, 8000, "keep")], "library_other.mkv": [(1, 8000, "keep")]}, str([f.to_dict() for f in rep["files"]])[:900])
    c.check("C1 scan: a fallback that lost its delay is found, another AC-3 is not", [(x.start.idx, x.shift_ms) for x in by["library_lost.mkv"].lost]
            == [(2, 8000)] and not by["library_other.mkv"].lost, str(by["library_lost.mkv"].to_dict()["lost"]) + str(by["library_other.mkv"].lost))
    c.check("C1 scan writes nothing", {n: sha(p(n)) for n in os.listdir(lib)} == sums)

    r = gap.fix_file(Ctx(), p("library.mkv"))
    c.check("C2 repair into a copy: three tracks, the original untouched", r.status == "fixed" and len(r.fixed) == 3
            and r.out_path == p("library.bez_mezery.mkv") and sha(p("library.mkv")) == sums["library.mkv"], str(r))
    if r.status == "fixed":
        x, y = t14.meta(p("library.mkv")), t14.meta(r.out_path)
        strip = lambda t: ([q[:9] for q in t[0]], t[1], t[2])  # noqa: E731  (without the time of the first packet)
        c.check("C2 names, languages, flags, order, chapters and title as before", strip(x) == strip(y)
                and t14.info(r.out_path)["container"]["properties"].get("title") == "Film", f"{x}\n{y}")
        c.check("C2 every sound at its place", all(near(t14.onset(r.out_path, i), t14.onset(p("library.mkv"), i)) for i in (2, 3, 4))
                and not gap.late(Ctx(), r.out_path))
        c.check("C2 again: nothing to repair, an existing copy is never overwritten", gap.fix_file(Ctx(), r.out_path).status == "nothing"
                and gap.fix_file(Ctx(), p("library.mkv")).reason == "output_exists")
    r = gap.fix_file(Ctx(), p("library_dts.mkv"), in_place=True)
    au = probe_tracks(Ctx(), p("library_dts.mkv"))["audio"]
    c.check("C3 DTS in place: the original track stays, AC-3 from zero added", r.status == "fixed" and r.added == 1 and [q["codec"] for q in au]
            == ["dts", "ac3"] and first(p("library_dts.mkv"), 2) == 0 and near(t14.onset(p("library_dts.mkv"), 2), t14.onset(m("library_dts.mkv"), 1)), f"{r} {au}")
    # 0.35.0-dev.15: H.265 straight from HandBrake, mkvmerge copies the header of the track into the first frame
    from trackforge_core.dts import first_frame
    merge = sys.modules["trackforge_core.dts.merge"]                # (dts.merge is the function)
    real_first, asked = merge.same_first_frame, []
    try:
        merge.same_first_frame = lambda *a: asked.append(1)
        q0 = gap.fix_file(Ctx(), m("library_hevc.mkv"), suffix=".hevc", check_lost=False)
        merge.same_first_frame = real_first
        q1 = gap.fix_file(Ctx(), m("library_hevc.mkv"), suffix=".hevc", check_lost=False)
    finally:
        merge.same_first_frame = real_first
    head, one = first_frame._read(Ctx(), m("library_hevc.mkv"), 0)
    two = first_frame._read(Ctx(), q1.out_path, 0)[1] if q1.out_path else []
    kinds = lambda x: [u[0] >> 1 & 63 for u in x]   # noqa: E731
    c.check(f"C3 H.265 that mkvmerge has not touched: repaired, the first frame {kinds(one)} → {kinds(two)}, header {kinds(head)}", asked == [1]
            and (q0.status, q0.reason, q0.detail) == ("refused", "check_packets", "track 0: frame 0 differs") and q1.status == "fixed"
            and 39 in kinds(two) and 39 not in kinds(one), f"{q0} {q1}")
    if q1.out_path:
        os.remove(q1.out_path)
    named = []
    for n, kw in (("library_dts", {}), ("library_dts20", {}), ("library_dts20", {"extra_name": "Compatibility Track"})):
        q = gap.fix_file(Ctx(), m(n + ".mkv"), suffix=".name", check_lost=False, **kw)
        x = probe_tracks(Ctx(), q.out_path)["audio"][-1]
        named.append((x["codec"], x["title_raw"], round(sum(z[1] for z in gap._packets(Ctx(), q.out_path, [x["idx"]], outd)[x["idx"]]) * 8 / 44000)))
        shutil.move(q.out_path, os.path.join(outd, f"named_{len(named)}.mkv"))
    c.check(f"C3 0.35.0-dev.14: the added track is named by its real bit rate, or by the caller: {[z[1:] for z in named]}", [z[:2] for z in named]
            == [("ac3", "Compatibility DD 640kbps"), ("ac3", "Compatibility DD 256kbps"), ("ac3", "Compatibility Track")]
            and all(abs(z[2] - k) <= k * 0.05 for z, k in zip(named, (640, 256, 256))), str(named))
    c.check("C3 once more: nothing to do, the DTS is reported as kept", (lambda q: q.status == "nothing" and len(q.kept) == 1)(gap.fix_file(Ctx(), p("library_dts.mkv"))))
    r = gap.fix_file(Ctx(), p("library_lost.mkv"), in_place=True)
    c.check("C4 fallback that lost its delay: moved back by 8 s and filled, bit by bit the same", r.status == "fixed" and r.added == 0
            and near(t14.onset(p("library_lost.mkv"), 2), t14.onset(m("library_lost.mkv"), 1)) and [q[1:] for q in pk(p("library_lost.mkv"), 2, outd)[250:]]
            == [q[1:] for q in pk(m("library_lost.mkv"), 2, outd)] and not gap.scan_file(Ctx(), p("library_lost.mkv")).lost, str(r))
    c.check("C4 nothing left behind", not [n for n in os.listdir(lib) if n.startswith("_")], str(os.listdir(lib)))

    # ---------------------------------------------------------------- D
    real = gap._silence

    def one_more(ctx, s, frames, tmp):
        return real(ctx, s, frames + 1, tmp)
    gap._silence = one_more                       # the trap of the encoder: one silent frame too many
    try:
        out, ev, _t = put("eac3", 7777)
    finally:
        gap._silence = real
    c.check("D1 one silent frame too many (32 ms): noticed, the track is encoded instead and sits right",
            any(e["code"] == "gap.join_failed" for e in ev) and near(t14.onset(out, 2), 12.777) and first(out, 2) == 0, str(ev)[-400:])
    # ---------------------------------------------------------------- E
    for name, want in (("ac3_30", "3.0"), ("ac3_21", "2.1"), ("eac3_40", "4.0"), ("ac3_quad", "quad(side)"), ("ac3", "5.1(side)"), ("eac3_st", "stereo")):
        src = layouts(m(f"dub_{name}.mkv"), 1)
        out, ev, _t = put(name, 9000)
        c.check(f"E1 {name}: silence in the placement of the film ({', '.join(src)}), it does not change in the track, lossless", src == [want]
                and layouts(out, 2) == src and first(out, 2) <= 32 and not any(e["code"] == "gap.join_failed" for e in ev), f"{layouts(out, 2)} {str(ev)[-300:]}")
    seen = []
    w = Watched(progress=seen.append)
    once = os.path.join(outd, "once")
    os.makedirs(once)
    for n in ("library.mkv", "library_small.mkv"):
        shutil.copy(m(n), once)
    f = os.path.join(once, "library.mkv")
    r = gap.fix_file(w, f)
    n = len(w.whole_reads(f))
    # one read for the check and both AC-3 tracks, one for mkvmerge; the FLAC is encoded and compared straight from the film
    c.check(f"E2 the film is read once for the check and all joined tracks, once by mkvmerge ({n} with the FLAC)", r.status == "fixed" and n == 4,
            f"{r} " + " | ".join(" ".join(x)[-200:] for x in w.whole_reads(f)))
    c.check(f"E2 progress only grows, to the end ({len(seen)} steps)", len(seen) >= 4 and seen == sorted(seen) and seen[-1] == 1.0, str(seen))
    full = lambda p: os.path.normcase(os.path.abspath(p))  # noqa: E731  (--work can be relative or with other slashes)
    parts = [x[x.index("-o") + 1] for x in w.cmds if "-o" in x and full(os.path.dirname(x[x.index("-o") + 1])) == full(once)]
    c.check("E3 the unfinished film is not .mkv (Plex must not see it)", len(parts) == 1 and parts[0].endswith(".part"), str(parts))
    os.remove(os.path.join(once, "library.bez_mezery.mkv"))
    w = Watched(fail="matroska", collect=True)
    r = gap.fix_file(w, f)
    c.check("E4 tracks cannot be taken out at once: each is read from the film, the result is the same", r.status == "fixed"
            and [x["method"] for x in r.fixed] == ["join", "join", "encode"] and any(e["code"] == "gap.copy_failed" for e in w.events), str(r))
    f = os.path.join(once, "library_small.mkv")
    r = gap.fix_file(Ctx(), f)
    c.check("E5 a lost delay under 0.5 s: only the delay, the rest compared", r.status == "fixed" and r.fixed == [{"idx": 2, "method": "delay", "gap_ms": 400, "lost": True}]
            and first(r.out_path, 2) == 400, str(r))
    r = gap.fix_file(Ctx(), m("library_video.mkv"), suffix=".t17")
    c.check("E6 the picture begins 42 ms late: repaired (0.35.0-dev.7 refused it: the start of the file moved with the audio)", r.status == "fixed"
            and [first(r.out_path, i) for i in (0, 1)][0] == 42 and first(r.out_path, 1) <= 32, str(r))
    if r.out_path:
        os.remove(r.out_path)
    folder = os.path.join(outd, "cancel")
    os.makedirs(folder)
    shutil.copy(m("library.mkv"), folder)
    f = os.path.join(folder, "library.mkv")
    seen, err = [], None
    try:
        gap.fix_file(Ctx(cancel=lambda: any(e == "gap.merge" for e in seen), on_event=lambda e: seen.append(e["code"])), f, in_place=True)
    except Cancelled as e:
        err = e
    c.check("D2 cancelled: the file as it was, nothing left behind", err is not None and sha(f) == sums["library.mkv"] and os.listdir(folder) == ["library.mkv"])
    rc, data, e = cli("gap", "scan", folder)
    c.check("D3 command line gap scan", rc == 0 and data["totals"]["with_gap"] == 1 and data["files"][0]["gaps"][0]["first_ms"] == 21007, f"{data} {e[-200:]}")
    rc, data, e = cli("gap", "fix", folder)
    c.check("D3 command line gap fix", rc == 0 and data["totals"]["fixed"] == 1 and os.path.exists(os.path.join(folder, "library.bez_mezery.mkv")),
            f"{data} {e[-200:]}")
    suite, app = t14.make(os.path.join(REPO, "legacy", "TrackForge.py"), "tf_new17")
    out = os.path.join(outd, "app.mkv")
    ok = t14.pair(app, suite, m("good.mkv"), m("dub_eac3.mkv"), out, 1.0, 21.017, 0.0)
    c.check("D4 the app: filled, said in the log, no warning of the integrity check", ok is True and first(out, 2) <= 32
            and any("bezztrátově" in x for x in app._lines) and not any("začíná až" in x and "VAROVÁNÍ" in x for x in app._lines), str(app._lines)[-600:])
    del app._lines[:]
    app.verify_mkv_integrity(m("library.mkv"))
    c.check("D4 the integrity check warns about a finished film with a gap", sum("VAROVÁNÍ INTEGRITY: Zvuk" in x for x in app._lines) == 3, str(app._lines))

    # ---------------------------------------------------------------- F
    names = ("library", "library_dts", "library_video", "late_ac3", "late_flac", "late_mp3", "late_dts", "good")
    here = {}
    for who in ("with", "without"):
        here[who] = os.path.join(outd, f"{who}_numpy")
        os.makedirs(here[who])
        for n in (*names, "library_lost"):
            shutil.copy(m(n + ".mkv"), here[who])
    without = lambda n: os.path.join(here["without"], n + ".mkv")  # noqa: E731
    want = {n: gap.fix_file(Ctx(), os.path.join(here["with"], n + ".mkv"), in_place=True).to_dict() for n in names}
    lost = sha(without("library_lost"))
    todo = {n: [without(n), {"check_lost": False}] for n in names}
    todo["refused"] = [without("library_lost"), {}]
    r = subprocess.run([sys.executable, "-c", NO_NUMPY, core_zip(os.path.join(outd, "core.zip")), json.dumps(todo)], capture_output=True, cwd=outd)
    try:
        res = json.loads(r.stdout.decode("utf-8"))
    except ValueError:
        res = None
    if c.check("F1 the core loads from a .zip and works with numpy forbidden", bool(res) and not res["numpy"] and "core.zip" in res["core"],
               r.stderr.decode("utf-8", "replace")[-600:]):
        same = ("status", "reason", "fixed", "kept", "added")
        for n in names:
            x = res["files"][n]
            late = [t for t in x["after"] if t > mux.LIMIT_MS]
            c.check(f"F2 {n} without numpy: {x['status']}, starts {x['before']} → {x['after']} ms, every packet as with numpy",
                    {k: x[k] for k in same} == {k: want[n][k] for k in same} and x["status"] == ("nothing" if n == "good" else "fixed")
                    and len(late) == len(x["kept"]) and packets_of(without(n)) == packets_of(os.path.join(here["with"], n + ".mkv")), str(x))
        x = res["files"]["refused"]
        c.check("F3 a lost delay cannot be looked for without numpy: said so, the film as it was", (x["status"], x["reason"]) == ("error", "needs_numpy")
                and sha(without("library_lost")) == lost and "needs_numpy" in res["scan"]["error"], str(x))
        c.check("F3 nothing left behind", not [n for n in os.listdir(here["without"]) if n.startswith("_")], str(os.listdir(here["without"])))
    found = []
    real_lost = gap.find_lost
    gap.find_lost = lambda *a, **k: found.append(1) or real_lost(*a, **k)
    try:
        r1 = gap.fix_file(Ctx(), without("library_lost"), suffix=".f4", check_lost=False)
        r2 = gap.fix_file(Ctx(), without("library_lost"), suffix=".f4")
    finally:
        gap.find_lost = real_lost
    f = os.path.join(outd, "open.mkv")
    shutil.copy(m("library.mkv"), f)
    before = sha(f)
    with denied(f):
        r = gap.fix_file(Ctx(), f, in_place=True)
    c.check("F5 the film is open in another program at the end: said so, the film stays byte for byte, nothing left behind", (r.status, r.reason) == ("error", "replace_failed")
            and os.path.exists(f) and sha(f) == before and not [x for x in os.listdir(outd) if x.endswith(".part")], f"{r} {os.listdir(outd)}")
    c.check("F4 check_lost=False leaves the search out, otherwise it is done as before", r1.status == "nothing" and r2.status == "fixed"
            and found == [1] and r2.fixed[0]["lost"], f"{r1} {r2} {found}")

    # --- G
    film, res, ev = m("library_dts.mkv"), os.path.join(outd, "given.mkv"), []
    g = gap.scan_file(Ctx(), film)
    c.check("G1 a late DTS without an AC-3 of its language is something to do", len(g.gaps) == 1 and g.settled == [] and g.to_dict()["settled"] == [], str(g))
    r = gap.fix_file(Ctx(on_event=ev.append), film, out=res)
    c.check("G2 the result goes into the given file, the unfinished file was announced", r.status == "fixed" and r.out_path == res and os.path.exists(res)
            and [e["path"].endswith(".part") and not os.path.exists(e["path"]) for e in ev if e["code"] == "file.part"] == [True], f"{r} {ev}")
    asked, ev, elsewhere, real = [], [], os.path.join(outd, "elsewhere"), shutil.disk_usage
    os.makedirs(elsewhere)
    gap.shutil.disk_usage = lambda p: asked.append(p) or real(p)
    try:
        r = gap.fix_file(Ctx(on_event=ev.append), film, out=os.path.join(elsewhere, "film.mkv"))
    finally:
        gap.shutil.disk_usage = real
    c.check("G5 the result goes to another folder: the place is counted and the unfinished file lies there, not beside the film", r.status == "fixed" and os.listdir(elsewhere) == ["film.mkv"]
            and {one_path(p) for p in asked} == {one_path(elsewhere)} and [one_path(os.path.dirname(e["path"])) for e in ev if e["code"] == "file.part"] == [one_path(elsewhere)], f"{asked} {ev}")
    twice = os.path.join(outd, "two_originals.mkv")
    again = str(next(s.mkv_id for s in gap.starts(Ctx(), film) if s.codec == "dts"))
    rc = subprocess.run(["mkvmerge", "-q", "-o", twice, film, "--no-video", "--audio-tracks", again, "--no-global-tags", film], stdout=subprocess.DEVNULL).returncode
    if rc > 1:                                           # 1 = a warning
        raise RuntimeError(f"mkvmerge {rc}")
    r2 = gap.fix_file(Ctx(), twice, out=os.path.join(outd, "two_fixed.mkv"))
    c.check("G4 two late originals of one language: both stay, one AC-3 is added", r2.status == "fixed" and r2.added == 1 and len(r2.kept) == 2
            and sorted(x["ac3_added"] for x in r2.kept) == [False, True], str(r2))
    g = gap.scan_file(Ctx(), res)
    c.check("G3 with the added AC-3 the late DTS is settled: nothing left to do", [x.idx for x in g.gaps] == g.settled and len(g.settled) == 1, str(g))
    return c.done()


def near(x, y, tol=EXACT):
    return x is not None and y is not None and abs(x - y) <= tol


if __name__ == "__main__":
    sys.exit(main())
