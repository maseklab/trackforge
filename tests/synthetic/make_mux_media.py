"""Generates small synthetic films for the test of putting the result together (t14): 40 s of picture, tracks whose
sound starts at a known time (silence, then a tone from 5 s), subtitles in every form and chapters.

Usage:  python make_mux_media.py <output_folder>      Requires ffmpeg (libx264) and mkvmerge.
"""
import os
import subprocess
import sys

MEDIA_VERSION = "1"
ASS = """[Script Info]
ScriptType: v4.00+
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,1,2,10,10,10,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\i1}%s{\\i0}
Dialogue: 0,0:00:05.00,0:00:07.00,Default,,0,0,0,,Druhy
"""
CHAPTERS = "CHAPTER01=00:00:00.000\nCHAPTER01NAME=%s\nCHAPTER02=00:00:20.000\nCHAPTER02NAME=%s 2\n"


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)

    def p(name):
        return os.path.join(out_dir, name)

    def ff(*a):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)

    def mk(out, *a):
        subprocess.run(["mkvmerge", "-q", "-o", p(out), *a], check=True)

    def text(name, content, enc="utf-8"):
        with open(p(name), "w", encoding=enc, newline="\n") as fh:
            fh.write(content)

    def srt(a, b):
        return f"1\n00:00:01,000 --> 00:00:03,000\n{a}\n\n2\n00:00:10,000 --> 00:00:12,000\n{b}\n"

    for name, rate, dur in (("v24.mkv", "24", 40), ("v25.mkv", "25", 46)):
        ff("-f", "lavfi", "-i", f"testsrc=size=160x90:rate={rate}", "-t", str(dur), "-c:v", "libx264", "-preset",
           "ultrafast", "-pix_fmt", "yuv420p", p(name))
    for name, hz, dur, codec in (("en.ac3", 440, 40, "ac3"), ("en2.ac3", 550, 40, "ac3"), ("cz.ac3", 660, 46, "ac3"),
                                 ("sk.ac3", 770, 46, "ac3"), ("cz.flac", 660, 46, "flac"), ("tone.flac", 660, 30, "flac")):
        ff("-f", "lavfi", "-i", f"aevalsrc='if(gt(t,5),0.5*sin(2*PI*{hz}*t),0)':s=48000:d={dur}", "-c:a", codec,
           *(["-b:a", "192k"] if codec == "ac3" else []), p(name))
    text("en.srt", srt("Hello", "World"))
    text("cz.srt", srt("Ahoj", "Světe"))
    text("forced.srt", srt("Nápis", "Cedule"))
    text("cp1250.srt", srt("Příliš žluťoučký", "kůň"), "cp1250")
    text("cz.ass", ASS % "Ahoj")
    text("en.ass", ASS % "Hello")
    text("good_ch.txt", CHAPTERS % ("Good", "Good"))
    text("dub_ch.txt", CHAPTERS % ("Dub", "Dub"))
    ff("-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1", p("cover.jpg"))

    mk("good.mkv", "--chapters", p("good_ch.txt"), p("v24.mkv"), "--language", "0:eng", "--track-name", "0:Main", p("en.ac3"),
       "--language", "0:eng", "--track-name", "0:Commentary", "--commentary-flag", "0:yes", p("en2.ac3"),
       "--language", "0:eng", p("en.srt"))
    for out, audio in (("dub.mkv", "cz.ac3"), ("dub_flac.mkv", "cz.flac")):
        mk(out, "--chapters", p("dub_ch.txt"), p("v25.mkv"), "--language", "0:cze", "--track-name", "0:Dabing", p(audio),
           "--language", "0:slo", p("sk.ac3"), "--language", "0:cze", "--forced-display-flag", "0:yes", p("forced.srt"),
           "--language", "0:cze", p("cz.srt"))
    # the whole dub file starts one second later
    mk("dub_late.mkv", "--sync", "0:1000", p("v25.mkv"), "--sync", "0:1000", "--language", "0:cze", p("cz.ac3"))
    # a lossless track at zero, moved later, moved earlier
    for name, d in (("loss_0", 0), ("loss_plus", 2500), ("loss_minus", -1500)):
        mk(name + ".mkv", p("v24.mkv"), "--language", "0:cze", "--sync", f"0:{d}", p("tone.flac"))
    mk("ass.mkv", p("v24.mkv"), "--language", "0:eng", p("en.ac3"), "--language", "0:cze", "--hearing-impaired-flag", "0:yes",
       p("cz.ass"), "--language", "0:eng", "--commentary-flag", "0:yes", p("en.ass"),
       "--attachment-mime-type", "image/jpeg", "--attach-file", p("cover.jpg"))
    mk("silent.mkv", p("v24.mkv"))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "mux_media")
