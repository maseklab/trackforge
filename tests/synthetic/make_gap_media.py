"""Generates small films for the gap at the start of an audio track (t17): 40 s of picture and one dub per codec whose tone
begins 5 s after the start of the track.

Usage:  python make_gap_media.py <output_folder>      Requires a full ffmpeg (libx264, libmp3lame) and mkvmerge.
"""
import os
import subprocess
import sys

MEDIA_VERSION = "6"
CODECS = {"ac3": ("ac3", ["-c:a", "ac3", "-b:a", "448k"], 6), "eac3": ("eac3", ["-c:a", "eac3", "-b:a", "640k"], 6),
          "eac3_st": ("eac3", ["-c:a", "eac3", "-b:a", "192k"], 2), "aac": ("mka", ["-c:a", "aac", "-b:a", "192k"], 2),
          "mp3": ("mp3", ["-c:a", "libmp3lame", "-b:a", "192k"], 2), "flac": ("flac", ["-c:a", "flac"], 6),
          "pcm": ("wav", ["-c:a", "pcm_s16le"], 2), "truehd": ("thd", ["-strict", "-2", "-c:a", "truehd"], 6),
          "dts": ("dts", ["-strict", "-2", "-c:a", "dca", "-b:a", "1509k"], 6)}


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)

    def p(name):
        return os.path.join(out_dir, name)

    def ff(*a):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)

    def mk(out, *a):
        subprocess.run(["mkvmerge", "-q", "-o", p(out), *a], check=True)

    ff("-f", "lavfi", "-i", "testsrc=size=160x90:rate=24", "-t", "60", "-c:v", "libx264", "-preset", "ultrafast", "-g", "24",
       "-keyint_min", "24", "-sc_threshold", "0", "-pix_fmt", "yuv420p", p("v.mkv"))
    ff("-f", "lavfi", "-i", "sine=frequency=440:duration=60:sample_rate=48000", "-ac", "2", "-c:a", "ac3", "-b:a", "192k", p("en.ac3"))
    # a tone with a changing pitch and loudness: every place sounds different (needed to tell where a piece belongs)
    tone = "if(gt(t,5),(0.3+0.2*sin(1.7*t))*sin(2*PI*(400+90*sin(0.9*t)+7*t)*t),0)"
    for name, (ext, enc, ch) in CODECS.items():
        ff("-f", "lavfi", "-i", f"aevalsrc='{tone}':s=48000:d=36", "-af", f"pan={'5.1(side)' if ch == 6 else 'stereo'}|" + "|".join(
            f"c{k}=c0" for k in range(ch)), *enc, p(f"cz_{name}.{ext}"))
        mk(f"dub_{name}.mkv", p("v.mkv"), "--language", "0:cze", "--track-name", "0:Dabing", p(f"cz_{name}.{ext}"))
    mk("good.mkv", "--title", "Film", p("v.mkv"), "--language", "0:eng", p("en.ac3"))
    with open(p("cz.srt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("1\n00:00:01,000 --> 00:00:03,000\nAhoj\n")
    # a dub that begins 3 s late by itself (real films do), then moved to both sides
    for name in ("ac3", "mp3", "flac", "dts"):
        ext = CODECS[name][0]
        mk(f"late_{name}.mkv", p("v.mkv"), "--sync", "0:3000", "--language", "0:cze", p(f"cz_{name}.{ext}"))
    # rare placements of the channels: the number of channels alone does not tell them apart
    for name, codec, layout, ch in (("ac3_30", "ac3", "3.0", 3), ("ac3_21", "ac3", "2.1", 3), ("eac3_40", "eac3", "4.0", 4), ("ac3_quad", "ac3", "quad(side)", 4)):
        ff("-f", "lavfi", "-i", f"aevalsrc='{tone}':s=48000:d=36", "-af", f"pan={layout}|" + "|".join(f"c{k}=c0" for k in range(ch)),
           "-c:a", codec, "-b:a", "384k", p(f"cz_{name}.{codec}"))
        mk(f"dub_{name}.mkv", p("v.mkv"), "--language", "0:cze", p(f"cz_{name}.{codec}"))
    # a finished film as the library has it: names, flags, chapters
    with open(p("ch.txt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("CHAPTER01=00:00:00.000\nCHAPTER01NAME=Start\n")
    mk("library.mkv", "--title", "Film", "--chapters", p("ch.txt"), p("v.mkv"), "--language", "0:eng", p("en.ac3"),
       "--sync", "0:21007", "--language", "0:cze", "--track-name", "0:Dabing", "--default-track", "0:yes", p("cz_eac3.eac3"),
       "--sync", "0:9001", "--language", "0:slo", "--commentary-flag", "0:yes", "--default-track", "0:no", p("cz_ac3.ac3"),
       "--sync", "0:6000", "--language", "0:ger", p("cz_flac.flac"), "--language", "0:cze", p("cz.srt"))
    mk("library_dts.mkv", p("v.mkv"), "--sync", "0:8000", "--language", "0:cze", "--track-name", "0:Kino", p("cz_dts.dts"))
    ff("-i", p("cz_dts.dts"), "-ac", "2", "-c:a", "dca", "-strict", "-2", "-b:a", "768k", p("cz_dts20.dts"))
    mk("library_dts20.mkv", p("v.mkv"), "--sync", "0:8000", "--language", "0:cze", p("cz_dts20.dts"))
    # H.265 as it comes from HandBrake: not touched by mkvmerge yet, the settings of x265 (SEI) only in the header of the track
    ff("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24", "-t", "60", "-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=none",
       "-pix_fmt", "yuv420p10le", p("v265.mkv"))
    ff("-i", p("v265.mkv"), "-itsoffset", "8", "-i", p("cz_ac3.ac3"), "-map", "0:v", "-map", "1:a", "-c", "copy", "-metadata:s:a:0", "language=cze",
       p("library_hevc.mkv"))
    # what TrackForge up to 0.35.0-dev.5 made: the fallback of a track with a gap begins at zero
    ff("-i", p("cz_dts.dts"), "-c:a", "ac3", "-b:a", "448k", p("fb.ac3"))
    mk("library_lost.mkv", p("v.mkv"), "--sync", "0:8000", "--language", "0:cze", p("cz_dts.dts"),
       "--language", "0:cze", "--track-name", "0:Compatibility DD 448kbps", p("fb.ac3"))
    mk("library_small.mkv", p("v.mkv"), "--sync", "0:400", "--language", "0:cze", p("cz_dts.dts"), "--language", "0:cze", p("fb.ac3"))
    mk("library_video.mkv", "--sync", "0:42", p("v.mkv"), "--sync", "0:7000", "--language", "0:cze", p("cz_ac3.ac3"))
    # the same tracks where the AC-3 is right (another dub that begins at zero and is something else)
    mk("library_other.mkv", p("v.mkv"), "--sync", "0:8000", "--language", "0:cze", p("cz_dts.dts"), "--language", "0:cze", p("en.ac3"))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "gap_media")
