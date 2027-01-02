"""The tracks of two films as they are compared: every file is read once."""
import os
import uuid

import numpy as np

from ..measure import SR_MEASURE, stream_info
from ..mux import TIMELINE_FILTER, from_start
from ..probe import get_duration
from .ear import listen


def hear(ctx, tracks, tmp, keep=False):
    """[Ear] of whole tracks, in the time of the container; every file is read once. keep: also the decoded tracks (8 kHz, 16 bit)
    stay: [(Ear, path, channels)]"""
    names, by_path = [], {}
    for n, t in enumerate(tracks):
        names.append(os.path.join(tmp, f"ear_{uuid.uuid4().hex[:6]}.raw"))
        by_path.setdefault(t.path, []).append(n)
    seen = os.path.join(tmp, "ear_progress.txt")
    for k, (path, items) in enumerate(by_path.items()):
        if os.path.exists(seen):
            os.remove(seen)
        cmd = [ctx.tools.ffmpeg, "-v", "error", "-nostdin", "-y", "-progress", seen, *from_start(path), "-i", path]
        for n in items:
            cmd += ["-map", f"0:{tracks[n].idx}", "-af", TIMELINE_FILTER, "-ar", str(SR_MEASURE), "-c:a", "pcm_s16le", "-f", "s16le", names[n]]
        with ctx.span(0.8 * k / len(by_path), 0.8 * (k + 1) / len(by_path)):
            ctx.run(cmd, tick=ctx.watch_ffmpeg(seen, get_duration(ctx, path)))
    out = []
    for n, t in enumerate(tracks):
        channels = stream_info(ctx, t)[0]
        size = 2 * channels
        total = os.path.getsize(names[n]) // size
        with open(names[n], "rb") as fh:
            def read(a, b):
                x = np.zeros((b - a, channels), np.float32)
                lo, hi = max(0, a), min(total, b)
                if hi > lo:
                    fh.seek(lo * size)
                    x[lo - a:hi - a] = np.frombuffer(fh.read((hi - lo) * size), dtype=np.int16).reshape(-1, channels)
                return x
            e = listen(read, total, ctx.check)
        ctx.progress(0.8 + 0.2 * (n + 1) / len(tracks))
        if keep:
            out.append((e, names[n], channels))
        else:
            os.remove(names[n])
            out.append(e)
    return out
