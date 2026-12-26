"""Generates small synthetic films with everything the cleaner deals with (t15): title, advertising tags, tags of tracks and
chapters, attachments, fonts, a cover picture that became a video track, names of tracks, Default flags.

Usage:  python make_clean_media.py <output_folder>      Requires ffmpeg (libx264), mkvmerge and mkvpropedit.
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
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,Ahoj
"""


def simple(items):
    return "".join(f"<Simple><Name>{k}</Name><String>{v}</String></Simple>" for k, v in items)


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)

    def p(name):
        return os.path.join(out_dir, name)

    def ff(*a):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)

    def mk(out, *a):
        subprocess.run(["mkvmerge", "-q", "-o", p(out), *a], check=True)

    def text(name, content):
        with open(p(name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)

    ff("-f", "lavfi", "-i", "testsrc=size=160x90:rate=24", "-t", "20", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt",
       "yuv420p", p("v.mkv"))
    ff("-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1", p("cover.jpg"))
    ff("-f", "lavfi", "-i", "testsrc=size=64x64:rate=1", "-t", "3", "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", p("pic.mkv"))
    for name, hz, rate in (("en", 440, "384k"), ("en_low", 440, "128k"), ("cz", 660, "192k"), ("cz_hi", 660, "448k"),
                           ("sk", 770, "192k"), ("comm", 330, "96k")):
        ff("-f", "lavfi", "-i", f"sine=frequency={hz}:duration=20:sample_rate=48000", "-ac", "2", "-c:a", "ac3", "-b:a", rate, p(name + ".ac3"))
    ff("-f", "lavfi", "-i", "aevalsrc='if(gt(t,5),0.5*sin(2*PI*660*t),0)':s=48000:d=18", "-c:a", "flac", p("tone.flac"))
    text("cz.srt", "1\n00:00:01,000 --> 00:00:03,000\nAhoj\n")
    text("cz.ass", ASS)
    text("ch.txt", "CHAPTER01=00:00:00.000\nCHAPTER01NAME=Start\n")
    text("font.ttf", "this is not a real font" * 20)
    text("global.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<Tags><Tag><Targets/>' + simple([
        ("ENCODING_PRESET", "Film HQ"), ("ENCODING_DATE", "2026-12-08T12:20:00Z"), ("AUDIO_SYNC_CHECK", "manual"),
        ("AUDIO_SYNC_DATE", "2026-01-01T00:00:00Z"), ("WEBSITE", "example.org"), ("ENCODER", "x")]) + "</Tag></Tags>")
    text("track.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<Tags><Tag><Targets/>' + simple([("SOURCE", "disc")]) + "</Tag></Tags>")

    audio = ["--language", "0:cze", "--track-name", "0:CZ Dolby Digital 2.0", p("cz.ac3"),
             "--language", "0:eng", "--track-name", "0:Commentary", "--commentary-flag", "0:yes", p("comm.ac3"),
             "--language", "0:eng", "--track-name", "0:English 5.1", "--tags", f"0:{p('track.xml')}", p("en_low.ac3"),
             "--language", "0:slo", "--track-name", "0:Nova", p("sk.ac3"),
             "--language", "0:cze", "--track-name", "0:Jan Novák", p("cz_hi.ac3"), "--language", "0:eng", p("en.ac3")]
    head = ["--title", "Film [example.org]", "--global-tags", p("global.xml"), "--chapters", p("ch.txt")]
    cover = ["--attachment-mime-type", "image/jpeg", "--attach-file", p("cover.jpg")]
    font = ["--attachment-mime-type", "font/ttf", "--attach-file", p("font.ttf")]
    mk("junk.mkv", *head, p("v.mkv"), *audio, "--language", "0:cze", "--track-name", "0:Titulky", p("cz.srt"), *cover, *font)
    mk("junk_ass.mkv", *head, p("v.mkv"), *audio[:5], "--language", "0:cze", p("cz.ass"), *cover, *font)
    mk("picture.mkv", *head, p("v.mkv"), p("pic.mkv"), *audio[:5], *cover)
    mk("only_picture.mkv", p("pic.mkv"), *audio[:5])
    mk("clean.mkv", "--no-global-tags", "--no-track-tags", p("v.mkv"), "--default-track", "0:no", "--language", "0:eng", p("en.ac3"), "--default-track", "0:no", "--language",
       "0:cze", p("cz.ac3"))
    mk("no_video.mkv", *audio)
    # the whole file starts one second later (tools/fix_dub_sync.py)
    mk("late.mkv", "--sync", "0:1000", p("v.mkv"), "--sync", "0:1000", "--language", "0:cze", p("tone.flac"))
    with open(p("media_version.txt"), "w", encoding="utf-8") as fh:
        fh.write(MEDIA_VERSION + "\n")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "clean_media")
