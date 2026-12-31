"""Builds MKV files with a DTS-HD track and its separate DTS core (as HandBrake / MakeMKV write them) and variants
with a KNOWN answer for trackforge_core.dts (analysis, proof, merge).

FFmpeg cannot encode DTS-HD, so a short sample is needed: a raw DTS-HD MA stream, e.g. one minute cut from your own
film (the sample never goes into the repository):
    ffmpeg -ss 1200 -i film.mkv -t 60 -map 0:a:0 -c copy -f dts sample.dts

Also shifted cores (CLAUDE.md 8.6) next to a control track, the same sound encoded into AC-3: the core later, DTS-HD later
(= the AC-3 made from the older core; the core is the default track) and a core without one frame in the middle – the
merge waits for a confirmation.

Requires: ffmpeg (dca_core, libx264, libx265, libsvtav1, mpeg2video, dca, ac3), mkvmerge.
Usage:  python make_dts_media.py <sample.dts> <output_folder>
Prints the expected result per file (pairs; merge: merged / refused / waiting + reason).
"""
import os
import subprocess
import sys

MEDIA_VERSION = "5"    # 5 = cores that differ only at the end, H.265 not touched by mkvmerge (0.35.0-dev.15)


def run(cmd):
    subprocess.run(cmd, check=True)


def ff(*args):
    run(["ffmpeg", "-v", "error", "-y", *args])


def dts_frames(data):
    """Raw DTS core (16-bit big endian, as FFmpeg writes it) split into frames by the sync word and FSIZE."""
    out, i = [], 0
    while i + 10 <= len(data):
        if data[i:i + 4] != b"\x7f\xfe\x80\x01":
            raise ValueError(f"no DTS sync word at byte {i}")
        size = ((int.from_bytes(data[i + 4:i + 8], "big") >> 4) & 0x3FFF) + 1
        out.append(data[i:i + size])
        i += size
    return out


def count_packets(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-show_entries", "stream=nb_read_packets",
                          "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip()
    return int(out.splitlines()[0])


def main(sample, out_dir):
    os.environ.setdefault("SVT_LOG", "1")
    os.makedirs(out_dir, exist_ok=True)
    p = lambda name: os.path.join(out_dir, name)  # noqa: E731
    dur = 60
    # Pictures: the codecs of a library (mkvmerge may add parameter sets to HEVC / H.264 / AV1 key frames)
    ff("-f", "lavfi", "-i", "testsrc2=size=160x90:rate=24", "-t", str(dur), "-c:v", "libx264", "-preset", "ultrafast",
       "-pix_fmt", "yuv420p", "-bf", "2", p("v_h264.mkv"))
    ff("-f", "lavfi", "-i", "testsrc2=size=160x90:rate=24", "-t", str(dur), "-c:v", "libx265", "-preset", "ultrafast",
       "-x265-params", "log-level=none", "-pix_fmt", "yuv420p", p("v_hevc.mkv"))
    ff("-f", "lavfi", "-i", "testsrc2=size=160x96:rate=24", "-t", str(dur), "-c:v", "libsvtav1", "-preset", "12",
       "-pix_fmt", "yuv420p", p("v_av1.mkv"))
    ff("-f", "lavfi", "-i", "testsrc2=size=160x96:rate=24", "-t", str(dur), "-c:v", "mpeg2video", "-q:v", "8", p("v_mpeg2.mkv"))

    ff("-i", sample, "-t", str(dur), "-c", "copy", "-f", "dts", p("hd.dts"))
    ff("-i", p("hd.dts"), "-c", "copy", "-bsf:a", "dca_core", "-f", "dts", p("core.dts"))
    n = count_packets(p("hd.dts"))
    ff("-i", p("hd.dts"), "-c", "copy", "-frames:a", str(n - 1), "-f", "dts", p("hd_short1.dts"))
    for k in (6, 7):
        ff("-i", p("hd.dts"), "-c", "copy", "-frames:a", str(n - k), "-f", "dts", p(f"hd_short{k}.dts"))
    ff("-i", p("core.dts"), "-c", "copy", "-frames:a", str(n - 200), "-f", "dts", p("core_short.dts"))
    with open(p("core.dts"), "rb") as fh:
        core = bytearray(fh.read())
    frames = dts_frames(bytes(core))
    if len(frames) != n:
        raise SystemExit(f"core: {len(frames)} frames, DTS-HD {n}")
    with open(p("core_gap.dts"), "wb") as fh:         # one frame missing in the middle
        fh.write(b"".join(frames[:n // 2] + frames[n // 2 + 1:]))
    last = bytearray(core)
    last[-300] ^= 0x5A                            # other bits only in the very last frame
    with open(p("core_last.dts"), "wb") as fh:
        fh.write(last)
    frame = len(core) // n
    pos = (n // 2) * frame + frame // 2           # one byte in the middle of the audio data of one frame
    core[pos] ^= 0x5A
    with open(p("core_bad.dts"), "wb") as fh:
        fh.write(core)
    # Timestamps of the core with jitter: every 25th frame 2 ms later (real files: MKV keeps whole ms, every track is
    # rounded on its own) – still the same frames, the proof must accept it
    with open(p("core_jitter_ts.txt"), "w", encoding="utf-8") as fh:
        fh.write("# timestamp format v2\n")
        for i in range(n):
            fh.write(f"{i * 512 / 48.0 + (2.0 if i % 25 == 12 else 0.0):.3f}\n")
    ff("-i", p("hd.dts"), "-ac", "2", "-c:a", "dca", "-strict", "-2", "-b:a", "768k", p("dts20.dts"))
    ff("-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", str(dur), "-c:a", "ac3", "-b:a", "192k", p("cz.ac3"))
    ff("-i", p("hd.dts"), "-ac", "6", "-c:a", "ac3", "-b:a", "640k", "-f", "ac3", p("control.ac3"))   # the same sound, AC-3
    with open(p("sub.srt"), "w", encoding="utf-8") as fh:
        fh.write("1\n00:00:01,000 --> 00:00:03,000\nAhoj\n\n2\n00:00:30,000 --> 00:00:32,000\nSvete\n")
    with open(p("chapters.txt"), "w", encoding="utf-8") as fh:
        fh.write("CHAPTER01=00:00:00.000\nCHAPTER01NAME=Zacatek\nCHAPTER02=00:00:30.000\nCHAPTER02NAME=Pulka\n")
    with open(p("tags.xml"), "w", encoding="utf-8") as fh:
        fh.write('<?xml version="1.0"?><Tags><Tag><Targets/><Simple><Name>ENCODING_PRESET</Name><String>test</String></Simple>'
                 '<Simple><Name>AUDIO_SYNC_CHECK</Name><String>verified</String></Simple></Tag></Tags>')
    with open(p("note.txt"), "w", encoding="utf-8") as fh:
        fh.write("attachment\n")

    def mkv(name, video, audios, extras=True, glob=()):
        cmd = ["mkvmerge", "-q", "-o", p(name), *glob]
        if extras:
            cmd += ["--chapters", p("chapters.txt"), "--global-tags", p("tags.xml"),
                    "--attachment-mime-type", "text/plain", "--attach-file", p("note.txt")]
        cmd += ["--default-track-flag", "0:1", p(video)]
        for src, lang, default, title, *opts in audios:
            cmd += ["--language", f"0:{lang}", "--default-track-flag", f"0:{1 if default else 0}"]
            if title:
                cmd += ["--track-name", f"0:{title}"]
            cmd += list(opts[0]) if opts else []
            cmd.append(p(src))
        if extras:
            cmd += ["--language", "0:cze", "--default-track-flag", "0:0", p("sub.srt")]
        run(cmd)

    HD, CORE = ("hd.dts", "eng", True, "Surround"), ("core.dts", "eng", False, "Surround")
    mkv("pair_h264.mkv", "v_h264.mkv", [HD, CORE, ("cz.ac3", "cze", False, "")])
    mkv("pair_hevc.mkv", "v_hevc.mkv", [HD, CORE])
    with open(p("chapters_hb.txt"), "w", encoding="utf-8") as fh:             # numbered 1, 2 as HandBrake does
        fh.write(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=30083\ntitle=Zacatek\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=30083\nEND=60000\ntitle=Pulka\n")
    ff("-i", p("v_hevc.mkv"), "-i", p("hd.dts"), "-i", p("core.dts"), "-i", p("chapters_hb.txt"), "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map_chapters", "3", "-c", "copy",
       "-metadata:s:a", "language=eng", p("pair_hevc_raw.mkv"))            # as from HandBrake: the SEI of x265 only in the header
    mkv("pair_av1.mkv", "v_av1.mkv", [HD, CORE])
    mkv("pair_mpeg2.mkv", "v_mpeg2.mkv", [HD, CORE])
    mkv("default_core.mkv", "v_h264.mkv", [("hd.dts", "eng", False, ""), ("core.dts", "eng", True, "")])
    mkv("two_langs.mkv", "v_h264.mkv", [HD, CORE, ("hd.dts", "cze", False, "CZ"), ("core.dts", "cze", False, "CZ")])
    mkv("core_differs.mkv", "v_h264.mkv", [HD, ("core_bad.dts", "eng", False, "")])
    mkv("core_extra1.mkv", "v_h264.mkv", [("hd_short1.dts", "eng", True, ""), CORE])
    mkv("core_extra6.mkv", "v_h264.mkv", [("hd_short6.dts", "eng", True, ""), CORE])
    mkv("core_extra7.mkv", "v_h264.mkv", [("hd_short7.dts", "eng", True, ""), CORE])
    mkv("core_last.mkv", "v_h264.mkv", [HD, ("core_last.dts", "eng", False, "")])
    mkv("core_short.mkv", "v_h264.mkv", [HD, ("core_short.dts", "eng", False, "")])
    mkv("stereo_dts.mkv", "v_h264.mkv", [HD, ("dts20.dts", "eng", False, "Commentary")], extras=False)
    mkv("hd_only.mkv", "v_h264.mkv", [HD], extras=False)
    mkv("core_only.mkv", "v_h264.mkv", [CORE], extras=False)
    mkv("core_jitter.mkv", "v_h264.mkv", [HD, ("core.dts", "eng", False, "", ["--timestamps", "0:" + p("core_jitter_ts.txt")])],
        glob=("--disable-lacing",))           # every frame its own timestamp (laced frames get derived ones)
    mkv("core_shifted.mkv", "v_h264.mkv", [HD, ("core.dts", "eng", False, "", ["--sync", "0:69"])])
    mkv("partial.mkv", "v_h264.mkv", [HD, CORE, ("hd.dts", "cze", False, "CZ"), ("core_bad.dts", "cze", False, "CZ")])
    CTRL = ("control.ac3", "eng", False, "AC-3")
    mkv("shifted_core.mkv", "v_h264.mkv", [HD, ("core.dts", "eng", False, "", ["--sync", "0:69"]), CTRL], extras=False)
    mkv("shifted_hd.mkv", "v_h264.mkv", [("hd.dts", "eng", False, "", ["--sync", "0:69"]), ("core.dts", "eng", True, ""), CTRL], extras=False)
    mkv("shifted_gap.mkv", "v_h264.mkv", [HD, ("core_gap.dts", "eng", False, ""), CTRL], extras=False)

    expected = {
        "pair_h264.mkv": (1, "merged", None),
        "pair_hevc.mkv": (1, "merged", None),
        "pair_hevc_raw.mkv": (1, "merged", None),
        "pair_av1.mkv": (1, "merged", None),
        "pair_mpeg2.mkv": (1, "merged", None),
        "default_core.mkv": (1, "merged", None),
        "two_langs.mkv": (2, "merged", None),
        "core_differs.mkv": (1, "refused", "core_differs"),
        "core_extra1.mkv": (1, "merged", None),
        "core_extra6.mkv": (1, "merged", None),
        "core_extra7.mkv": (1, "refused", "core_differs"),
        "core_last.mkv": (1, "merged", None),
        "core_short.mkv": (1, "merged", None),
        "stereo_dts.mkv": (0, "nothing", "no_pairs"),
        "hd_only.mkv": (0, "nothing", "no_pairs"),
        "core_only.mkv": (0, "nothing", "no_pairs"),
        "core_jitter.mkv": (1, "merged", None),
        "core_shifted.mkv": (1, "waiting", "needs_confirmation"),
        "partial.mkv": (2, "merged", None),
        "shifted_core.mkv": (1, "waiting", "needs_confirmation"),
        "shifted_hd.mkv": (1, "waiting", "needs_confirmation"),
        "shifted_gap.mkv": (1, "waiting", "needs_confirmation"),
    }
    for f in os.listdir(out_dir):
        if f.endswith((".dts", ".ac3", ".srt", ".txt", ".xml")) or f.startswith("v_"):
            os.remove(p(f))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")
    print(f"Sample: {n} DTS-HD frames. Expected (pairs, merge status, reason):")
    for k, v in expected.items():
        print(f"  {k:20} {v}")
    return expected


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    main(sys.argv[1], sys.argv[2])
