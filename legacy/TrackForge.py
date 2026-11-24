import os
import sys
import re
import json
import uuid
import shutil
import hashlib
import tempfile
import threading
import subprocess
import unicodedata
from pathlib import Path
from fractions import Fraction
import numpy as np
from scipy import signal
from scipy.io import wavfile
import tkinter as tk
from tkinter import filedialog, ttk, messagebox
from tkinter.scrolledtext import ScrolledText

if os.name == 'nt':
    CREATE_NO_WINDOW = 0x08000000
else:
    CREATE_NO_WINDOW = 0

APP_NAME = "TrackForge"
APP_VERSION = "0.1.0-dev.1"

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trackforge_config.json")
# Nastavení z MKV Master Suite se při prvním spuštění převezme, pokud nové ještě neexistuje
LEGACY_CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mkv_master_config.json")
SKIP_SLOT_LABEL = "--- PŘESKOČIT (PRÁZDNÝ SLOT) ---"

# Přesné hodnoty snímkování (NTSC film = 24000/1001, ne zaokrouhlené 23.976)
FPS_23976 = 24000.0 / 1001.0

# Standardní převody snímkování: (název, tempo). tempo = cílové FPS / FPS zdroje dabingu
STANDARD_TEMPOS = [
    ("1:1 (Stejné FPS)", 1.0),
    ("25 -> 23.976 FPS (Zpomalení)", FPS_23976 / 25.0),
    ("24 -> 23.976 FPS (Zpomalení)", FPS_23976 / 24.0),
    ("25 -> 24 FPS (Zpomalení)", 24.0 / 25.0),
    ("23.976 -> 25 FPS (Zrychlení)", 25.0 / FPS_23976),
    ("24 -> 25 FPS (Zrychlení)", 25.0 / 24.0),
    ("23.976 -> 24 FPS (Zrychlení)", 24.0 / FPS_23976),
]

# Kodeky, které v MKV představují obrázek (obal/cover), ne skutečné video
PICTURE_CODEC_MARKERS = ["MJPEG", "JPEG", "PNG", "BMP", "GIF", "WEBP", "TIFF"]


def is_picture_video_track(mkv_track):
    """True, pokud je video stopa z mkvmerge -J ve skutečnosti obrázek (typicky cover art,
    který vznikl z přílohy při remuxu přes FFmpeg a usadil se jako stopa V_MJPEG)."""
    if mkv_track.get("type") != "video":
        return False
    props = mkv_track.get("properties", {})
    codec_txt = (str(mkv_track.get("codec", "")) + " " + str(props.get("codec_id", ""))).upper()
    return any(m in codec_txt for m in PICTURE_CODEC_MARKERS)

class CancelException(Exception):
    pass

def safe_float(val, default=0.0):
    try:
        if val is None:
            return default
        return float(str(val).replace('N/A', str(default)).strip().replace(',', '.'))
    except (ValueError, TypeError):
        return default

def safe_replace_file(src, dst):
    """
    Bezpečně nahradí cílový soubor zdrojovým i mezi různými disky (zabraňuje WinError 17).
    """
    if not os.path.exists(src):
        raise FileNotFoundError(f"Dočasný výstupní soubor nebyl nalezen: {src}")
    try:
        os.replace(src, dst)
    except OSError:
        if os.path.exists(dst):
            os.remove(dst)
        shutil.move(src, dst)

def parse_timecode_to_sec(tc_str):
    s = str(tc_str).strip().replace(',', '.')
    if not s:
        return None
    parts = s.split(':')
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        elif len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        else:
            return float(parts[0])
    except ValueError:
        return None

def normalize_lang(lang_str):
    l = str(lang_str).lower().strip()
    mapping = {
        "czech": "cze", "cesky": "cze", "ces": "cze", "cs": "cze", "cz": "cze", "cs-cz": "cze",
        "english": "eng", "en": "eng", "en-us": "eng", "en-gb": "eng",
        "slovak": "slo", "slovensky": "slo", "slk": "slo", "sk": "slo",
        "french": "fre", "fra": "fre", "fr": "fre",
        "german": "ger", "deu": "ger", "de": "ger",
        "spanish": "spa", "es": "spa",
        "italian": "ita", "it": "ita",
        "russian": "rus", "ru": "rus",
        "polish": "pol", "pl": "pol",
        "hungarian": "hun", "hu": "hun",
        "japanese": "jpn", "ja": "jpn"
    }
    if l in mapping:
        return mapping[l]
    if len(l) <= 3 and l:
        return l
    return "und"

def strip_diacritics(text):
    nfkd = unicodedata.normalize('NFKD', str(text))
    return "".join([c for c in nfkd if not unicodedata.combining(c)]).lower()

def is_duplicate_filename(filename):
    name = strip_diacritics(os.path.splitext(os.path.basename(filename))[0])
    if re.search(r'\b(duplikat|duplicate|kopie|copy)\b', name):
        return True
    if re.search(r'\(\s*\d+\s*\)$', name):
        return True
    return False

def extract_episode_key(filename):
    name = os.path.basename(filename)
    m = re.search(r'(?i)[sS](\d{1,2})\s*[._\-xX]?\s*[eE](\d{1,3})', name)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    m2 = re.search(r'(?i)(\d{1,2})[xX](\d{1,3})', name)
    if m2:
        return (int(m2.group(1)), int(m2.group(2)))
    m3 = re.search(r'(?i)(?:ep|episode|dil|díl|part|e)\s*[._\-]?\s*(\d{1,3})\b', name)
    if m3:
        return (1, int(m3.group(1)))
    return None

def extract_clean_episode_title(filename):
    stem = os.path.splitext(os.path.basename(filename))[0]
    stem = re.sub(r'(?i)\(\s*(?:duplik[aá]t|duplicate|kopie|copy|chyb[ií]|\d+)\s*\)', '', stem)
    m = re.search(r'(?i)[sS]\d{1,2}\s*[._\-xX]?\s*[eE]\d{1,3}\s*[\-_.:\s]*(.*)$', stem)
    raw_title = m.group(1).strip() if (m and m.group(1).strip()) else stem
    clean = strip_diacritics(raw_title)
    clean = re.sub(r'[^a-z0-9]+', ' ', clean).strip()
    return clean if len(clean) >= 3 else ""

def score_audio_track(t):
    score = int(t.get('channels', 2)) * 1000000
    c = t.get('codec', '').lower()
    if 'truehd' in c or 'mlp' in c: score += 90000
    elif 'dts' in c: score += 70000
    elif 'flac' in c or 'pcm' in c: score += 65000
    elif 'eac3' in c: score += 50000
    elif 'ac3' in c: score += 40000
    elif 'aac' in c: score += 30000
    score += (int(t.get('bit_rate', 0)) // 1000)
    if t.get('is_default', 0):
        score += 500
    if t.get('is_ad', 0):
        score -= 500000
    return score

def sort_audio_tracks(tracks):
    for t in tracks:
        t['score'] = score_audio_track(t)
    return sorted(tracks, key=lambda x: x['score'], reverse=True)

def sort_subs_tuple(tracks_tuple):
    for src, t in tracks_tuple:
        score = 0
        l = t['lang_raw'].lower()
        if l in ['cze', 'ces', 'cs']: score += 10000
        elif l in ['slo', 'slk', 'sk']: score += 8000
        elif l in ['eng', 'en']: score += 5000
        if t.get('forced', 0): score += 500
        t['score'] = score
    return sorted(tracks_tuple, key=lambda x: x[1]['score'], reverse=True)

def auto_pick_reference_pair(good_audios, bad_audios):
    if not good_audios or not bad_audios:
        return 0, 0
    for t in good_audios: t['score'] = score_audio_track(t)
    for t in bad_audios: t['score'] = score_audio_track(t)

    good_by_lang, bad_by_lang = {}, {}
    for idx, t in enumerate(good_audios):
        good_by_lang.setdefault(t['lang_raw'], []).append((t['score'], idx, t))
    for idx, t in enumerate(bad_audios):
        bad_by_lang.setdefault(t['lang_raw'], []).append((t['score'], idx, t))

    common_langs = set(good_by_lang.keys()).intersection(set(bad_by_lang.keys()))
    valid_common = [l for l in common_langs if l != 'und']
    priority_order = ['eng', 'cze', 'slo', 'ger', 'fre', 'spa', 'ita', 'rus', 'jpn']

    chosen_lang = None
    if valid_common:
        for p_lang in priority_order:
            if p_lang in valid_common:
                chosen_lang = p_lang
                break
        if not chosen_lang:
            chosen_lang = max(valid_common, key=lambda l: max(x[0] for x in good_by_lang[l]) + max(x[0] for x in bad_by_lang[l]))
    elif 'und' in common_langs:
        chosen_lang = 'und'

    if chosen_lang:
        best_g_idx = max(good_by_lang[chosen_lang], key=lambda x: x[0])[1]
        best_b_idx = max(bad_by_lang[chosen_lang], key=lambda x: x[0])[1]
        return best_g_idx, best_b_idx

    best_g_idx = max(enumerate(good_audios), key=lambda x: x[1]['score'])[0]
    best_b_idx = max(enumerate(bad_audios), key=lambda x: x[1]['score'])[0]
    return best_g_idx, best_b_idx

def make_track_signature(src_label, track_type, t):
    lang = t.get('lang_raw', 'und').upper()
    codec = t.get('codec', 'unknown').lower()
    title = t.get('title_raw', '').strip()
    def_str = " [DEFAULT]" if t.get('is_default', 0) else ""
    ad_str = " [AD-Popis]" if t.get('is_ad', 0) else ""
    if track_type == 'audio':
        ch = f"{t.get('channels', 2)}ch"
        return f"[{src_label} - ZVUK] {lang}{def_str}{ad_str} | {ch} {codec}" + (f" | {title}" if title else "")
    else:
        forced_str = " [FORCED]" if t.get('forced', 0) else ""
        return f"[{src_label} - TITULKY] {lang}{forced_str}{def_str} | {codec}" + (f" | {title}" if title else "")


class TrackForgeApp:
    def __init__(self, root):
        self.root = root
        self.root.title(f"🎬 {APP_NAME} {APP_VERSION} (Sync, Dávka, Forced PGS, ASS->SRT, Čistič Bordelu, AC3 Fallback & Integrita)")
        self.root.geometry("1200x970")
        self.root.minsize(1050, 840)

        self.cancel_flag = False
        self.current_proc = None
        self.last_radar_debug = None

        # --- Cesty k nástrojům ---
        self.ffmpeg_var = tk.StringVar()
        self.ffprobe_var = tk.StringVar()
        self.mkvmerge_var = tk.StringVar()
        self.mkvextract_var = tk.StringVar()
        self.mkvpropedit_var = tk.StringVar()
        self.bdsup2sub_var = tk.StringVar(value=r"D:\BDSup2Sub.jar")
        self.temp_dir_var = tk.StringVar(value=os.path.join(tempfile.gettempdir(), "MKV_SUITE_TEMP"))

        # --- Společné Post-Processing a Default Flag volby ---
        self.default_flag_mode = tk.StringVar(value="Vypnout u všech stop (vše NE)")
        self.post_forced_pgs = tk.BooleanVar(value=False)
        self.post_ass_to_srt = tk.BooleanVar(value=False)
        self.post_dedup_subs = tk.BooleanVar(value=True)
        self.post_clean_empty = tk.BooleanVar(value=False)
        self.post_clean_junk = tk.BooleanVar(value=True)
        self.post_ac3_fallback = tk.BooleanVar(value=False)
        self.ac3_fallback_mode = tk.StringVar(value="640k (AC3)")
        self.post_verify_integrity = tk.BooleanVar(value=True)
        self.ass_remove_fonts = tk.BooleanVar(value=True)

        # --- Samostatné předvolby pro Záložku 6 (Čistič bordelu) ---
        self.junk_clear_title = tk.BooleanVar(value=True)
        self.junk_clear_tags = tk.BooleanVar(value=True)
        self.junk_clear_attachments = tk.BooleanVar(value=True)
        self.junk_clear_default_flags = tk.BooleanVar(value=True)

        # --- Dávkové předvolby ---
        self.batch_keep_g_aud = tk.BooleanVar(value=True)
        self.batch_keep_g_sub = tk.BooleanVar(value=True)
        self.batch_keep_g_chap = tk.BooleanVar(value=True)
        self.batch_bad_aud_langs = tk.StringVar(value="cze, slo")
        self.batch_bad_sub_langs = tk.StringVar(value="cze, slo")
        self.batch_auto_stretch = tk.BooleanVar(value=False)
        self.batch_auto_trim = tk.BooleanVar(value=True)

        self.auto_detect_tools()
        self.load_config()

        self.build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    # =========================================================================
    # KONFIGURACE A NÁSTROJE
    # =========================================================================
    def auto_detect_tools(self):
        ff = shutil.which("ffmpeg")
        fp = shutil.which("ffprobe")
        mm = shutil.which("mkvmerge")
        me = shutil.which("mkvextract")
        mp = shutil.which("mkvpropedit")

        if ff: self.ffmpeg_var.set(ff)
        if fp: self.ffprobe_var.set(fp)

        default_mkv_dir = r"C:\Program Files\MKVToolNix"
        if mm:
            self.mkvmerge_var.set(mm)
        elif os.path.exists(os.path.join(default_mkv_dir, "mkvmerge.exe")):
            self.mkvmerge_var.set(os.path.join(default_mkv_dir, "mkvmerge.exe"))

        mkv_base = os.path.dirname(self.mkvmerge_var.get()) if self.mkvmerge_var.get() else default_mkv_dir

        if me:
            self.mkvextract_var.set(me)
        elif os.path.exists(os.path.join(mkv_base, "mkvextract.exe")):
            self.mkvextract_var.set(os.path.join(mkv_base, "mkvextract.exe"))

        if mp:
            self.mkvpropedit_var.set(mp)
        elif os.path.exists(os.path.join(mkv_base, "mkvpropedit.exe")):
            self.mkvpropedit_var.set(os.path.join(mkv_base, "mkvpropedit.exe"))

    def load_config(self):
        cfg_path = CONFIG_FILE if os.path.exists(CONFIG_FILE) else LEGACY_CONFIG_FILE
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("ffmpeg") and os.path.exists(data["ffmpeg"]): self.ffmpeg_var.set(data["ffmpeg"])
                if data.get("ffprobe") and os.path.exists(data["ffprobe"]): self.ffprobe_var.set(data["ffprobe"])
                if data.get("mkvmerge") and os.path.exists(data["mkvmerge"]): self.mkvmerge_var.set(data["mkvmerge"])
                if data.get("mkvextract") and os.path.exists(data["mkvextract"]): self.mkvextract_var.set(data["mkvextract"])
                if data.get("mkvpropedit") and os.path.exists(data["mkvpropedit"]): self.mkvpropedit_var.set(data["mkvpropedit"])
                if data.get("bdsup2sub"): self.bdsup2sub_var.set(data["bdsup2sub"])
                if data.get("temp_dir"): self.temp_dir_var.set(data["temp_dir"])

                self.default_flag_mode.set(data.get("default_flag_mode", "Vypnout u všech stop (vše NE)"))
                self.post_forced_pgs.set(data.get("post_forced_pgs", False))
                self.post_ass_to_srt.set(data.get("post_ass_to_srt", False))
                self.post_dedup_subs.set(data.get("post_dedup_subs", True))
                self.post_clean_empty.set(data.get("post_clean_empty", False))
                self.post_clean_junk.set(data.get("post_clean_junk", True))
                self.post_ac3_fallback.set(data.get("post_ac3_fallback", False))
                self.ac3_fallback_mode.set(data.get("ac3_fallback_mode", "640k (AC3)"))
                self.post_verify_integrity.set(data.get("post_verify_integrity", True))
                self.ass_remove_fonts.set(data.get("ass_remove_fonts", True))

                self.junk_clear_title.set(data.get("junk_clear_title", True))
                self.junk_clear_tags.set(data.get("junk_clear_tags", True))
                self.junk_clear_attachments.set(data.get("junk_clear_attachments", True))
                self.junk_clear_default_flags.set(data.get("junk_clear_default_flags", True))

                self.batch_keep_g_aud.set(data.get("batch_keep_g_aud", True))
                self.batch_keep_g_sub.set(data.get("batch_keep_g_sub", True))
                self.batch_keep_g_chap.set(data.get("batch_keep_g_chap", True))
                self.batch_bad_aud_langs.set(data.get("batch_bad_aud_langs", "cze, slo"))
                self.batch_bad_sub_langs.set(data.get("batch_bad_sub_langs", "cze, slo"))
                self.batch_auto_stretch.set(data.get("batch_auto_stretch", False))
                self.batch_auto_trim.set(data.get("batch_auto_trim", True))
            except Exception:
                pass

    def save_config(self, *args):
        data = {
            "ffmpeg": self.ffmpeg_var.get().strip(),
            "ffprobe": self.ffprobe_var.get().strip(),
            "mkvmerge": self.mkvmerge_var.get().strip(),
            "mkvextract": self.mkvextract_var.get().strip(),
            "mkvpropedit": self.mkvpropedit_var.get().strip(),
            "bdsup2sub": self.bdsup2sub_var.get().strip(),
            "temp_dir": self.temp_dir_var.get().strip(),
            "default_flag_mode": self.default_flag_mode.get(),
            "post_forced_pgs": self.post_forced_pgs.get(),
            "post_ass_to_srt": self.post_ass_to_srt.get(),
            "post_dedup_subs": self.post_dedup_subs.get(),
            "post_clean_empty": self.post_clean_empty.get(),
            "post_clean_junk": self.post_clean_junk.get(),
            "post_ac3_fallback": self.post_ac3_fallback.get(),
            "ac3_fallback_mode": self.ac3_fallback_mode.get(),
            "post_verify_integrity": self.post_verify_integrity.get(),
            "ass_remove_fonts": self.ass_remove_fonts.get(),
            "junk_clear_title": self.junk_clear_title.get(),
            "junk_clear_tags": self.junk_clear_tags.get(),
            "junk_clear_attachments": self.junk_clear_attachments.get(),
            "junk_clear_default_flags": self.junk_clear_default_flags.get(),
            "batch_keep_g_aud": self.batch_keep_g_aud.get(),
            "batch_keep_g_sub": self.batch_keep_g_sub.get(),
            "batch_keep_g_chap": self.batch_keep_g_chap.get(),
            "batch_bad_aud_langs": self.batch_bad_aud_langs.get(),
            "batch_bad_sub_langs": self.batch_bad_sub_langs.get(),
            "batch_auto_stretch": self.batch_auto_stretch.get(),
            "batch_auto_trim": self.batch_auto_trim.get()
        }
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
        except Exception:
            pass

    def on_close(self):
        self.save_config()
        self.cancel_sync()
        self.root.destroy()

    def log(self, text):
        def _append():
            self.console.config(state=tk.NORMAL)
            self.console.insert(tk.END, text + "\n")
            self.console.see(tk.END)
            self.console.config(state=tk.DISABLED)
        self.root.after(0, _append)

    def run_cancellable(self, cmd):
        if self.cancel_flag:
            raise CancelException()
        self.current_proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW
        )
        while True:
            if self.cancel_flag:
                self.current_proc.kill()
                raise CancelException()
            try:
                out, err = self.current_proc.communicate(timeout=0.4)
                break
            except subprocess.TimeoutExpired:
                pass
        # MKVToolNix vrací 1 = varování (výsledek je v pořádku). FFmpeg a ostatní vrací 1 = CHYBA.
        exe_name = os.path.basename(str(cmd[0])).lower()
        ok_codes = (0, 1) if exe_name.startswith("mkv") else (0,)
        if self.current_proc.returncode not in ok_codes and not self.cancel_flag:
            error_msg = err.strip() if err.strip() else out.strip()
            raise Exception(f"Proces selhal s kódem {self.current_proc.returncode}:\n{error_msg[-500:]}")
        return out

    def cancel_sync(self):
        self.cancel_flag = True
        if self.current_proc:
            try:
                self.current_proc.kill()
            except Exception:
                pass
        self.btn_global_cancel.config(state="disabled")

    # =========================================================================
    # METADATA & MKV/FFPROBE ANALÝZA (DETEKCE [DEFAULT] A [AD-POPIS])
    # =========================================================================
    def get_mkvmerge_info(self, filepath):
        try:
            cmd = [self.mkvmerge_var.get(), "-J", filepath]
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
            out = proc.stdout
            start = out.find('{')
            end = out.rfind('}') + 1
            if start != -1 and end != -1:
                return json.loads(out[start:end])
        except Exception as e:
            self.log(f"⚠️ Varování mkvmerge -J: {e}")
        return {}

    def get_tracks(self, filepath):
        cmd = [self.ffprobe_var.get(), "-v", "quiet", "-print_format", "json", "-show_streams", filepath]
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
            streams = json.loads(proc.stdout).get('streams', [])

            mkv_info = self.get_mkvmerge_info(filepath)
            mkv_v_tracks = [t for t in mkv_info.get('tracks', []) if t['type'] == 'video']
            mkv_a_tracks = [t for t in mkv_info.get('tracks', []) if t['type'] == 'audio']
            mkv_s_tracks = [t for t in mkv_info.get('tracks', []) if t['type'] == 'subtitles']

            # Obrázkové "video" stopy (cover art jako V_MJPEG apod.) se do výstupu nikdy nepřenášejí
            mkv_v_real = [t['id'] for t in mkv_v_tracks if not is_picture_video_track(t)]
            mkv_v = mkv_v_real if mkv_v_real else [t['id'] for t in mkv_v_tracks]
            audio_tracks, sub_tracks = [], []
            a_rel, s_rel = 0, 0
            v_ffprobe_id = None

            for s in streams:
                idx = s['index']
                c_type = s.get('codec_type', '')
                if c_type == 'video' and v_ffprobe_id is None and not s.get('disposition', {}).get('attached_pic', 0):
                    v_ffprobe_id = idx

                tags = {k.lower(): v for k, v in s.get('tags', {}).items()}
                disp = s.get('disposition', {})
                lang = normalize_lang(tags.get('language', 'und'))
                title = tags.get('title', '')
                codec = s.get('codec_name', '')

                if c_type == 'audio':
                    channels = s.get('channels', 2)
                    bit_rate = int(safe_float(s.get('bit_rate', 0), 0))
                    if bit_rate == 0 and 'bps' in tags:
                        bit_rate = int(safe_float(tags.get('bps', 0), 0))
                    kbps_str = f"{bit_rate//1000}kbps" if bit_rate > 0 else "VBR"

                    mkv_t = mkv_a_tracks[a_rel] if a_rel < len(mkv_a_tracks) else {}
                    mkv_id = mkv_t.get('id', idx)
                    mkv_props = mkv_t.get('properties', {})

                    is_default = 1 if (disp.get('default', 0) == 1 or mkv_props.get('default_track') is True) else 0
                    is_ad = 1 if (disp.get('visual_impaired', 0) == 1 or mkv_props.get('visual_impaired_track') is True or re.search(r'(?i)\b(ad|audio description|descriptive|nevidom)\b', title)) else 0
                    is_comm = 1 if (disp.get('comment', 0) == 1 or re.search(r'(?i)\b(commentary|koment[aá][rř])\b', title)) else 0

                    flags_str = ""
                    if is_default: flags_str += " [DEFAULT]"
                    if is_ad: flags_str += " [AD-Popis]"
                    if is_comm: flags_str += " [KOMENTÁŘ]"

                    label = f"[{idx}] {lang.upper()}{flags_str} | {channels}ch {codec} ({kbps_str}) | {title}"
                    audio_tracks.append({
                        "idx": idx, "mkv_id": mkv_id, "label": label, "lang_raw": lang,
                        "title_raw": title, "channels": channels, "bit_rate": bit_rate, "codec": codec,
                        "is_default": is_default, "is_ad": is_ad
                    })
                    a_rel += 1

                elif c_type == 'subtitle':
                    mkv_t = mkv_s_tracks[s_rel] if s_rel < len(mkv_s_tracks) else {}
                    mkv_id = mkv_t.get('id', idx)
                    mkv_props = mkv_t.get('properties', {})

                    forced = 1 if (disp.get('forced', 0) == 1 or mkv_props.get('forced_track') is True or 'forced' in title.lower()) else 0
                    is_default = 1 if (disp.get('default', 0) == 1 or mkv_props.get('default_track') is True) else 0
                    is_sdh = 1 if (disp.get('hearing_impaired', 0) == 1 or mkv_props.get('hearing_impaired_track') is True or 'sdh' in title.lower()) else 0

                    flags_str = ""
                    if forced: flags_str += " [FORCED]"
                    if is_default: flags_str += " [DEFAULT]"
                    if is_sdh: flags_str += " [SDH]"

                    label = f"[{idx}] {lang.upper()}{flags_str} | {codec} | {title}"
                    sub_tracks.append({
                        "idx": idx, "mkv_id": mkv_id, "label": label, "lang_raw": lang,
                        "title_raw": title, "codec": codec, "forced": forced, "is_default": is_default
                    })
                    s_rel += 1

            return {
                "audio": audio_tracks,
                "subs": sub_tracks,
                "mkv_v": mkv_v if mkv_v else [v_ffprobe_id if v_ffprobe_id is not None else 0]
            }
        except Exception:
            return {"audio": [], "subs": [], "mkv_v": [0]}

    def get_duration(self, filepath):
        try:
            cmd = [self.ffprobe_var.get(), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", filepath]
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, text=True, check=True, creationflags=CREATE_NO_WINDOW)
            return float(proc.stdout.strip())
        except Exception as e:
            # Dříve se tiše vracelo 300 s, což rozhodilo celé měření. Teď je to jasná chyba.
            raise RuntimeError(f"Nelze zjistit délku souboru '{os.path.basename(filepath)}' (ffprobe): {e}")

    def get_video_fps(self, filepath):
        try:
            cmd = [
                self.ffprobe_var.get(), "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=r_frame_rate",
                "-of", "default=noprint_wrappers=1:nokey=1", filepath
            ]
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, text=True, check=True, creationflags=CREATE_NO_WINDOW)
            rate_str = proc.stdout.strip()
            if "/" in rate_str:
                num, den = rate_str.split("/")
                return float(num) / float(den)
            return float(rate_str)
        except Exception:
            return None

    # =========================================================================
    # SPOLEČNÝ PANEL POST-PROCESSINGU A PŘÍZNAKU DEFAULT
    # =========================================================================
    def create_postprocess_bar(self, parent_widget):
        f_pp = tk.LabelFrame(parent_widget, text="🔧 Nastavení příznaku Default a Automatický Post-Processing výsledného MKV", font=("Arial", 9, "bold"), padx=8, pady=4)
        f_pp.pack(fill="x", padx=12, pady=3)

        row_top = tk.Frame(f_pp)
        row_top.pack(fill="x", pady=1)

        tk.Label(row_top, text="Příznak Default ve výstupu:").pack(side="left", padx=(2, 4))
        cb_def = ttk.Combobox(row_top, textvariable=self.default_flag_mode, values=[
            "Vypnout u všech stop (vše NE)",
            "Ponechat původní ze zdroje",
            "Automaticky (1. zvuk ANO, titulky NE)"
        ], width=30, state="readonly")
        cb_def.pack(side="left", padx=(0, 10))
        cb_def.bind("<<ComboboxSelected>>", self.save_config)

        tk.Checkbutton(row_top, text="🔊 Generovat AC3/EAC3 fallback:", variable=self.post_ac3_fallback, command=self.save_config).pack(side="left", padx=2)
        cb_ac3 = ttk.Combobox(row_top, textvariable=self.ac3_fallback_mode, values=[
            "640k (AC3)",
            "480k (EAC3)",
            "448k (AC3)"
        ], width=12, state="readonly")
        cb_ac3.pack(side="left", padx=(0, 8))
        cb_ac3.bind("<<ComboboxSelected>>", self.save_config)

        tk.Checkbutton(row_top, text="🧼 Vyčistit metadata/přílohy", variable=self.post_clean_junk, command=self.save_config).pack(side="left", padx=4)
        tk.Checkbutton(row_top, text="✅ Kontrola integrity", variable=self.post_verify_integrity, command=self.save_config).pack(side="left", padx=4)

        row_bot = tk.Frame(f_pp)
        row_bot.pack(fill="x", pady=2)
        tk.Checkbutton(row_bot, text="🔎 Vyhledat a vytáhnout CZ Forced PGS (BDSup2Sub)", variable=self.post_forced_pgs, command=self.save_config).pack(side="left", padx=4)
        tk.Checkbutton(row_bot, text="📝 Převést ASS/SSA titulky na čisté SRT", variable=self.post_ass_to_srt, command=self.save_config).pack(side="left", padx=4)
        tk.Checkbutton(row_bot, text="🛡️ Odstranit duplicitní titulky (podle obsahu)", variable=self.post_dedup_subs, command=self.save_config).pack(side="left", padx=4)
        tk.Checkbutton(row_bot, text="🧹 Vyčistit prázdné titulky", variable=self.post_clean_empty, command=self.save_config).pack(side="left", padx=4)
        return f_pp

    def resolve_default_flag(self, is_audio, src_idx, track_dict, default_a, default_s):
        mode = self.default_flag_mode.get()
        if "Vypnout" in mode:
            return "no"
        elif "Ponechat" in mode:
            return "yes" if track_dict.get('is_default', 0) else "no"
        else:
            if is_audio:
                return "yes" if (default_a and default_a[0] == src_idx and default_a[1]['idx'] == track_dict['idx']) else "no"
            else:
                return "no"

    def run_postprocessing_pipeline(self, mkv_file, expected_dur=None):
        if not os.path.exists(mkv_file):
            return
        if self.post_ac3_fallback.get():
            self.generate_ac3_fallback_in_mkv(mkv_file)
        if self.post_forced_pgs.get():
            self.process_forced_pgs_on_single_file(mkv_file)
        if self.post_ass_to_srt.get():
            self.convert_ass_to_srt_in_mkv(mkv_file, remove_fonts=self.ass_remove_fonts.get())
        if self.post_clean_empty.get():
            self.clean_single_mkv_subtitles(mkv_file)
        if self.post_dedup_subs.get():
            self.deduplicate_subtitles_in_mkv(mkv_file)
        if self.post_clean_junk.get():
            self.clean_junk_in_mkv(
                mkv_file,
                clear_title=True,
                clear_tags=True,
                clear_attachments=True,
                clear_default_flags=("Vypnout" in self.default_flag_mode.get())
            )
        if self.post_verify_integrity.get():
            self.verify_mkv_integrity(mkv_file, expected_dur=expected_dur)

    # =========================================================================
    # BLESKOVÝ ČISTIČ BORDELU (METADATA, TAGY, PŘÍLOHY, DEFAULT) + INTEGRITA
    # =========================================================================
    def remux_without_tracks(self, mkv_file, drop_video_ids=None, drop_sub_ids=None, tag="remux"):
        """Bezztrátově odstraní vybrané stopy přes mkvmerge (zachová přílohy, kapitoly, příznaky).
        Nahrazuje dřívější remux přes FFmpeg, který z obrázkových příloh dělal video stopy V_MJPEG."""
        drop_video_ids = sorted(set(drop_video_ids or []))
        drop_sub_ids = sorted(set(drop_sub_ids or []))
        if not drop_video_ids and not drop_sub_ids:
            return False
        target_dir = os.path.dirname(os.path.abspath(mkv_file))
        local_temp_mkv = os.path.join(target_dir, f"_{tag}_tmp_{uuid.uuid4().hex[:6]}.mkv")
        cmd = [self.mkvmerge_var.get(), "-o", local_temp_mkv]
        if drop_video_ids:
            cmd.extend(["--video-tracks", "!" + ",".join(str(i) for i in drop_video_ids)])
        if drop_sub_ids:
            cmd.extend(["--subtitle-tracks", "!" + ",".join(str(i) for i in drop_sub_ids)])
        cmd.append(mkv_file)
        try:
            self.run_cancellable(cmd)
            if os.path.exists(local_temp_mkv) and os.path.getsize(local_temp_mkv) > 10240:
                safe_replace_file(local_temp_mkv, mkv_file)
                return True
            self.log("   ⚠️ mkvmerge nevytvořil výstupní soubor, původní soubor ponechán beze změny.")
            return False
        finally:
            if os.path.exists(local_temp_mkv):
                try: os.remove(local_temp_mkv)
                except Exception: pass

    def ffprobe_sub_index_to_mkv_id(self, mkv_file):
        """Převod indexu titulkové stopy z ffprobe na ID stopy v mkvmerge (podle pořadí v rámci titulků)."""
        res = subprocess.run([self.ffprobe_var.get(), '-v', 'quiet', '-print_format', 'json', '-show_streams', mkv_file],
                             capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
        try:
            streams = json.loads(res.stdout).get('streams', [])
        except Exception:
            streams = []
        ff_subs = [s['index'] for s in streams if s.get('codec_type') == 'subtitle']
        mkv_subs = [t['id'] for t in self.get_mkvmerge_info(mkv_file).get('tracks', []) if t.get('type') == 'subtitles']
        if len(ff_subs) != len(mkv_subs):
            return None
        return dict(zip(ff_subs, mkv_subs))

    def remove_picture_tracks_in_mkv(self, mkv_file, mkv_info=None):
        """Odstraní obrázkové video stopy (cover art jako V_MJPEG/PNG), pokud v souboru zůstane skutečné video."""
        mkv_info = mkv_info or self.get_mkvmerge_info(mkv_file)
        videos = [t for t in mkv_info.get("tracks", []) if t.get("type") == "video"]
        pics = [t for t in videos if is_picture_video_track(t)]
        if not pics:
            return False
        if len(pics) == len(videos):
            self.log("   ⚠️ Soubor obsahuje jen obrázkovou video stopu, nechávám ji být.")
            return False
        desc = ", ".join(f"ID {t['id']} ({t.get('properties', {}).get('codec_id', t.get('codec', '?'))})" for t in pics)
        self.log(f"   🖼️ Nalezena obrázková video stopa (cover art): {desc} -> odstraňuji přes mkvmerge...")
        if self.remux_without_tracks(mkv_file, drop_video_ids=[t['id'] for t in pics], tag="nopic"):
            self.log(f"   ✨ Odstraněno {len(pics)} obrázkových video stop.")
            return True
        return False

    def clean_junk_in_mkv(self, mkv_file, clear_title=True, clear_tags=True, clear_attachments=True, clear_default_flags=False):
        self.log(f"\n🧼 Čistič metadat a příloh kontroluje: {os.path.basename(mkv_file)}")
        mkv_info = self.get_mkvmerge_info(mkv_file)
        if not mkv_info:
            self.log("   ❌ Nelze načíst hlavičku MKV.")
            return

        # Obrázkové video stopy (cover art) mkvpropedit odstranit neumí, musí se remuxovat.
        # Remux mění čísla stop, proto se hlavička po něm načítá znovu.
        if clear_attachments and self.remove_picture_tracks_in_mkv(mkv_file, mkv_info):
            mkv_info = self.get_mkvmerge_info(mkv_file)
            if not mkv_info:
                self.log("   ❌ Nelze načíst hlavičku MKV po odstranění obrázkové stopy.")
                return

        propedit = self.mkvpropedit_var.get()
        if not propedit or not os.path.exists(propedit):
            cand = os.path.join(os.path.dirname(self.mkvmerge_var.get()), "mkvpropedit.exe")
            if os.path.exists(cand):
                propedit = cand
                self.mkvpropedit_var.set(cand)

        tracks = mkv_info.get("tracks", [])
        attachments = mkv_info.get("attachments", [])
        has_ass_subs = any(
            t.get("type") == "subtitles" and any(x in (t.get("codec", "") + " " + t.get("properties", {}).get("codec_id", "")).upper() for x in ["ASS", "SSA"])
            for t in tracks
        )

        if propedit and os.path.exists(propedit):
            args = [propedit, mkv_file]
            changes_desc = []

            if clear_title:
                container_title = mkv_info.get("container", {}).get("properties", {}).get("title", "")
                if container_title:
                    args.extend(["--edit", "info", "--delete", "title"])
                    changes_desc.append(f"smazán Title ('{container_title}')")

            if clear_tags and (mkv_info.get("global_tags") or mkv_info.get("track_tags")):
                args.extend(["--tags", "all:"])
                changes_desc.append("vymazány XML tagy")
            elif clear_tags:
                args.extend(["--tags", "all:"])

            if clear_attachments and attachments:
                removed_att = 0
                kept_fonts = 0
                for att in attachments:
                    att_id = att.get("id")
                    att_name = att.get("file_name", "").lower()
                    att_mime = att.get("content_type", "").lower()
                    is_font = any(att_name.endswith(ext) for ext in [".ttf", ".otf", ".ttc", ".woff"]) or "font" in att_mime
                    if is_font and has_ass_subs:
                        kept_fonts += 1
                        continue
                    if att_id is not None:
                        args.extend(["--delete-attachment", str(att_id)])
                        removed_att += 1
                if removed_att > 0:
                    changes_desc.append(f"odstraněno {removed_att} příloh" + (f" (ponecháno {kept_fonts} fontů pro ASS)" if kept_fonts else ""))

            if clear_default_flags:
                def_cleared = 0
                for t in tracks:
                    if t.get("type") in ["audio", "subtitles"]:
                        if t.get("properties", {}).get("default_track") is True:
                            track_no = t.get("properties", {}).get("number")
                            if track_no is not None:
                                # '@' = číslo stopy. Dříve '=' (to je UID), mkvpropedit pak skončil chybou
                                # a neprovedl NIC z čištění (ani titulek, tagy, přílohy).
                                args.extend(["--edit", f"track:@{track_no}", "--set", "flag-default=0"])
                                def_cleared += 1
                if def_cleared > 0:
                    changes_desc.append(f"vypnut Default u {def_cleared} stop")

            if len(args) > 2:
                proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="ignore", creationflags=CREATE_NO_WINDOW)
                if proc.returncode in (0, 1):
                    info_txt = ", ".join(changes_desc) if changes_desc else "vyčištěny tagy/hlavička"
                    self.log(f"   ✨ In-Place vyčištěno (mkvpropedit): {info_txt}.")
                else:
                    self.log(f"   ⚠️ Varování mkvpropedit: {(proc.stderr or proc.stdout).strip()[-200:]}")
            else:
                self.log("   ✅ Hlavička i přílohy jsou již čisté.")
        else:
            self.log("   ⚠️ mkvpropedit.exe nebyl nalezen – zkontrolujte Záložku 8.")

    def verify_mkv_integrity(self, mkv_file, expected_dur=None):
        self.log(f"\n✅ Kontrola integrity (Stream Contract Verifier): {os.path.basename(mkv_file)}")
        if not os.path.exists(mkv_file) or os.path.getsize(mkv_file) < 10240:
            self.log("   ❌ KRITICKÁ CHYBA INTEGRITY: Výstupní soubor neexistuje nebo je prázdný!")
            return False

        tracks = self.get_tracks(mkv_file)
        try:
            dur_out = self.get_duration(mkv_file)
        except RuntimeError as e:
            self.log(f"   ❌ CHYBA INTEGRITY: {e}")
            return False
        v_ids = tracks.get("mkv_v", [])
        a_list = tracks.get("audio", [])
        s_list = tracks.get("subs", [])

        pic_tracks = [t for t in self.get_mkvmerge_info(mkv_file).get("tracks", []) if is_picture_video_track(t)]
        if pic_tracks:
            self.log(f"   ⚠️ VAROVÁNÍ INTEGRITY: Soubor obsahuje {len(pic_tracks)} obrázkovou video stopu (cover art). Odstraní ji Čistič bordelu.")

        if not v_ids:
            self.log("   ❌ CHYBA INTEGRITY: Výstupní soubor neobsahuje žádnou video stopu!")
            return False
        if not a_list:
            self.log("   ❌ CHYBA INTEGRITY: Výstupní soubor neobsahuje žádnou zvukovou stopu!")
            return False

        if expected_dur and expected_dur > 10:
            diff_dur = abs(dur_out - expected_dur)
            if diff_dur > 2.5:
                self.log(f"   ⚠️ VAROVÁNÍ INTEGRITY: Délka výstupu ({dur_out:.1f}s) se liší od zdroje ({expected_dur:.1f}s) o {diff_dur:.1f}s!")
            else:
                self.log(f"   ✨ Integrita OK: Video v pořádku, délka sedí ({dur_out:.1f}s, odchylka {diff_dur:.2f}s), Zvuků: {len(a_list)}, Titulků: {len(s_list)}.")
        else:
            self.log(f"   ✨ Integrita OK: Video v pořádku ({dur_out:.1f}s), Zvuků: {len(a_list)}, Titulků: {len(s_list)}.")
        return True

    # =========================================================================
    # GENERÁTOR AC3 / EAC3 FALLBACK STOPY Z BEZZTRÁTOVÉHO AUDIA (640k / 480k / 448k)
    # =========================================================================
    def is_lossless_or_hd_audio(self, track_dict, mkv_codec_id=""):
        c = (track_dict.get('codec', '') + " " + mkv_codec_id + " " + track_dict.get('title_raw', '')).lower()
        # Dříve stačil podřetězec 'ma' kdekoli v názvu stopy (např. 'Prima', 'Kinema') -> falešně bezztrátové
        if any(x in c for x in ['truehd', 'mlp', 'flac', 'pcm', 'dtshd', 'dts-hd']) or re.search(r'\bdts[\s\-:]*(hd)?[\s\-:]*ma\b', c):
            return True
        if 'dts' in c and int(track_dict.get('bit_rate', 0)) == 0:
            return True
        return False

    def generate_ac3_fallback_in_mkv(self, mkv_file):
        mode_str = self.ac3_fallback_mode.get()
        if "480" in mode_str:
            target_codec = "eac3"
            target_bitrate = "480k"
            title_suffix = "Compatibility DD+ 480kbps"
        elif "448" in mode_str:
            target_codec = "ac3"
            target_bitrate = "448k"
            title_suffix = "Compatibility DD 448kbps"
        else:
            target_codec = "ac3"
            target_bitrate = "640k"
            title_suffix = "Compatibility DD 640kbps"

        self.log(f"\n🔊 Kontrola bezztrátového audia pro generování {target_codec.upper()} ({target_bitrate}) fallbacku: {os.path.basename(mkv_file)}")
        mkv_info = self.get_mkvmerge_info(mkv_file)
        tracks_info = self.get_tracks(mkv_file)
        aud_tracks = tracks_info.get('audio', [])
        if not aud_tracks or not mkv_info:
            return

        langs_with_ac3 = set()
        for a in aud_tracks:
            if a.get('codec', '').lower() in ['ac3', 'eac3'] and not a.get('is_ad', 0):
                langs_with_ac3.add(a['lang_raw'])

        mkv_track_codecs = {t['id']: t.get('properties', {}).get('codec_id', '') for t in mkv_info.get('tracks', [])}

        candidates = []
        for a in aud_tracks:
            if a['lang_raw'] in langs_with_ac3 or a.get('is_ad', 0):
                continue
            if self.is_lossless_or_hd_audio(a, mkv_track_codecs.get(a['mkv_id'], '')):
                candidates.append(a)
                langs_with_ac3.add(a['lang_raw'])

        if not candidates:
            self.log("   -> Žádná bezztrátová stopa bez existujícího AC3/EAC3 ekvivalentu nebyla nalezena. Přeskakuji.")
            return

        temp_dir = tempfile.mkdtemp(dir=self.temp_dir_var.get() if os.path.exists(self.temp_dir_var.get()) else None)
        target_dir = os.path.dirname(os.path.abspath(mkv_file))
        local_temp_mkv = os.path.join(target_dir, f"_ac3fb_tmp_{uuid.uuid4().hex[:6]}.mkv")
        try:
            generated_map = {}
            for a in candidates:
                if self.cancel_flag:
                    raise CancelException()
                out_ext = ".eac3" if target_codec == "eac3" else ".ac3"
                out_audio = os.path.join(temp_dir, f"fallback_{a['mkv_id']}{out_ext}")
                out_ch = min(6, int(a.get('channels', 6)))
                br_use = "256k" if out_ch <= 2 else target_bitrate
                self.log(f"   -> Generuji {target_codec.upper()} ({br_use}, {out_ch}ch) ze stopy [{a['idx']}] ({a['lang_raw'].upper()} {a['codec']})...")
                cmd_ff = [
                    self.ffmpeg_var.get(), "-y", "-v", "warning",
                    "-i", mkv_file, "-map", f"0:{a['idx']}",
                    "-c:a", target_codec, "-ac", str(out_ch), "-b:a", br_use,
                    out_audio
                ]
                self.run_cancellable(cmd_ff)
                if os.path.exists(out_audio):
                    generated_map[a['mkv_id']] = (out_audio, a)

            if not generated_map:
                return

            cmd = [self.mkvmerge_var.get(), "-o", local_temp_mkv]

            if "Vypnout" in self.default_flag_mode.get():
                for t in mkv_info.get("tracks", []):
                    cmd.extend(["--default-track", f"{t['id']}:no"])

            cmd.append(mkv_file)

            inp_map = {}
            curr_inp = 1
            for mkv_id, (aud_path, a_info) in generated_map.items():
                cmd.extend([
                    "--language", f"0:{a_info['lang_raw']}",
                    "--default-track", "0:no",
                    "--track-name", f"0:{title_suffix}",
                    aud_path
                ])
                inp_map[mkv_id] = curr_inp
                curr_inp += 1

            track_order = []
            for t in mkv_info.get("tracks", []):
                tid = t["id"]
                track_order.append(f"0:{tid}")
                if tid in inp_map:
                    track_order.append(f"{inp_map[tid]}:0")

            if track_order:
                cmd.extend(["--track-order", ",".join(track_order)])

            self.log("   -> Muxuji novou kompatibilní stopu do MKV...")
            self.run_cancellable(cmd)
            if os.path.exists(local_temp_mkv):
                safe_replace_file(local_temp_mkv, mkv_file)
                self.log(f"   ✅ HOTOVO: Vložena záložní {target_codec.upper()} ({target_bitrate}) stopa!")
        finally:
            if os.path.exists(local_temp_mkv):
                try: os.remove(local_temp_mkv)
                except Exception: pass
            shutil.rmtree(temp_dir, ignore_errors=True)

    # =========================================================================
    # STAVBA GRAFICKÉHO ROZHRANÍ (8 ZÁLOŽEK)
    # =========================================================================
    def build_ui(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=5)

        self.tab_single = ttk.Frame(self.notebook)
        self.tab_batch = ttk.Frame(self.notebook)
        self.tab_manual = ttk.Frame(self.notebook)
        self.tab_forced = ttk.Frame(self.notebook)
        self.tab_ass2srt = ttk.Frame(self.notebook)
        self.tab_junk = ttk.Frame(self.notebook)
        self.tab_cleaner = ttk.Frame(self.notebook)
        self.tab_settings = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_single, text=" 🎬 1. Synchronizace 1:1 ")
        self.notebook.add(self.tab_batch, text=" 📦 2. Dávka Seriálů ")
        self.notebook.add(self.tab_manual, text=" 🛠️ 3. Manuální Chirurg ")
        self.notebook.add(self.tab_forced, text=" 🔎 4. Auto Forced PGS ")
        self.notebook.add(self.tab_ass2srt, text=" 📝 5. ASS na SRT & Deduplikace ")
        self.notebook.add(self.tab_junk, text=" 🧼 6. Čistič Bordelu, AC3 Fallback & Integrita ")
        self.notebook.add(self.tab_cleaner, text=" 🧹 7. Čistič Prázdných Titulků ")
        self.notebook.add(self.tab_settings, text=" ⚙️ 8. Cesty a Nastavení ")

        self.build_tab_single()
        self.build_tab_batch()
        self.build_tab_manual()
        self.build_tab_forced()
        self.build_tab_ass2srt()
        self.build_tab_junk()
        self.build_tab_cleaner()
        self.build_tab_settings()

        bottom_frame = tk.Frame(self.root)
        bottom_frame.pack(fill="both", expand=False, padx=10, pady=4)

        ctrl_bar = tk.Frame(bottom_frame)
        ctrl_bar.pack(fill="x", pady=2)

        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(ctrl_bar, variable=self.progress_var, maximum=100)
        self.progress_bar.pack(side="left", fill="x", expand=True, padx=(0, 10))

        self.btn_global_cancel = tk.Button(ctrl_bar, text="🛑 STORNO PROBÍHAJÍCÍ OPERACE", command=self.cancel_sync, bg="#d9534f", fg="white", font=("Arial", 9, "bold"), state="disabled")
        self.btn_global_cancel.pack(side="right")

        tk.Button(ctrl_bar, text="📈 Zobrazit graf posledního skenu", command=self.show_radar_graph, bg="#e6ccff", font=("Arial", 8, "bold")).pack(side="right", padx=5)
        tk.Button(ctrl_bar, text="🗑️ Vyčistit log", command=self.clear_log, font=("Arial", 8)).pack(side="right", padx=5)

        self.console = ScrolledText(bottom_frame, height=10, bg="#121212", fg="#00ff66", font=("Consolas", 9), state=tk.DISABLED)
        self.console.pack(fill="both", expand=True, pady=2)

        self.log("✅ MKV Master Suite v35 připravena.")
        self.log("🔧 Opraven přesun souborů mezi různými disky (WinError 17) – výsledný dočasný MKV se nyní skládá přímo na cílovém disku a je jištěn funkcí safe_replace_file().")

    def clear_log(self):
        self.console.config(state=tk.NORMAL)
        self.console.delete(1.0, tk.END)
        self.console.config(state=tk.DISABLED)

    def show_radar_graph(self):
        if not self.last_radar_debug:
            messagebox.showinfo("Graf skenu", "Zatím neproběhl žádný sken radaru.", parent=self.root)
            return

        dbg = self.last_radar_debug
        win = tk.Toplevel(self.root)
        win.title(f"📈 Graf akustického radaru: {dbg['title']}")
        win.geometry("760x480")

        tk.Label(
            win,
            text=f"Soubor: {dbg['title']}   |   Detekované tempo: {dbg['tempo']:.6f}   |   Počáteční posun: {dbg['delay_sec']:.3f} s ({int(dbg['delay_sec']*1000)} ms)",
            font=("Arial", 10, "bold"), pady=8
        ).pack()

        canvas = tk.Canvas(win, bg="#181818", width=720, height=360, highlightthickness=1, highlightbackground="#444")
        canvas.pack(padx=15, pady=5, fill="both", expand=True)

        all_pts = dbg['all_results']
        valid_pts = set(dbg['valid_results'])
        dur = dbg['dur']
        if not all_pts:
            return

        offsets = [o for _, o in all_pts]
        min_o, max_o = min(offsets), max(offsets)
        span_o = max(1.0, max_o - min_o)
        min_y, max_y = min_o - span_o * 0.15, max_o + span_o * 0.15
        pad_l, pad_r, pad_t, pad_b = 65, 30, 25, 40
        w_c, h_c = 720 - pad_l - pad_r, 360 - pad_t - pad_b

        def to_xy(p_val, o_val):
            x = pad_l + (p_val * w_c)
            y = pad_t + h_c - ((o_val - min_y) / (max_y - min_y)) * h_c
            return x, y

        for i in range(5):
            frac = i / 4.0
            y_val = min_y + frac * (max_y - min_y)
            _, y_px = to_xy(0, y_val)
            canvas.create_line(pad_l, y_px, pad_l + w_c, y_px, fill="#2e2e2e")
            canvas.create_text(pad_l - 8, y_px, text=f"{y_val:.1f}s", fill="#aaaaaa", anchor="e", font=("Consolas", 8))

        for pct in [0.1, 0.3, 0.5, 0.7, 0.9]:
            x_px, _ = to_xy(pct, min_y)
            canvas.create_line(x_px, pad_t, x_px, pad_t + h_c, fill="#2e2e2e")
            canvas.create_text(x_px, pad_t + h_c + 15, text=f"{int(pct*100)}% ({int(dur*pct//60)}m)", fill="#aaaaaa", font=("Consolas", 8))

        tempo = dbg['tempo']
        delay_sec = dbg['delay_sec']
        w_half = dbg.get('win_sec', 300.0) / 2.0
        t1, t2 = dur * 0.08 + w_half, dur * 0.92 + w_half
        o1 = t1 * (1.0 - tempo) + delay_sec * tempo
        o2 = t2 * (1.0 - tempo) + delay_sec * tempo
        x1, y1 = to_xy(0.08, o1)
        x2, y2 = to_xy(0.92, o2)
        canvas.create_line(x1, y1, x2, y2, fill="#00ccff", width=2, dash=(6, 3))

        for idx_pt, (p, o) in enumerate(all_pts, 1):
            x, y = to_xy(p, o)
            is_val = (p, o) in valid_pts
            color = "#00ff66" if is_val else "#ff4444"
            r = 5 if is_val else 4
            canvas.create_oval(x - r, y - r, x + r, y + r, fill=color, outline="white")
            canvas.create_text(x, y - 10, text=f"#{idx_pt} ({o:.2f}s)", fill=color, font=("Consolas", 8))

        tk.Label(win, text="🟢 Zelené body = Stabilní shoda   |   🔴 Červené body = Ignorovaná odchylka   |   🔵 Modrá čára = Sklon FPS", fg="#333").pack(pady=4)

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 1: SYNCHRONIZACE 1:1 (FILMY)
    # -------------------------------------------------------------------------
    def build_tab_single(self):
        self.s_file_good, self.s_file_bad = "", ""
        self.s_t_good = {"audio": [], "subs": [], "mkv_v": [0]}
        self.s_t_bad = {"audio": [], "subs": [], "mkv_v": [0]}

        frame_files = tk.Frame(self.tab_single)
        frame_files.pack(fill="x", padx=10, pady=4)

        fg = tk.LabelFrame(frame_files, text="KVALITNÍ ZDROJ (Základ obrazu - vidíte [DEFAULT] a [AD-Popis])", font=("Arial", 10, "bold"), padx=10, pady=4)
        fg.pack(side="left", fill="both", expand=True, padx=5)

        self.btn_s_good = tk.Button(fg, text="1. Vybrat KVALITNÍ film", command=self.load_single_good, bg="#d9edf7", font=("Arial", 9, "bold"))
        self.btn_s_good.pack(fill="x", pady=2)

        self.var_s_chap_good = tk.BooleanVar(value=True)
        tk.Checkbutton(fg, text="Ponechat KAPITOLY z tohoto souboru", variable=self.var_s_chap_good).pack(anchor="w")

        tk.Label(fg, text="Zvukové stopy k ponechání (Ctrl pro více):").pack(anchor="w")
        self.lb_s_good_aud = tk.Listbox(fg, height=4, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_s_good_aud.pack(fill="x")

        tk.Label(fg, text="Titulky k ponechání:").pack(anchor="w")
        self.lb_s_good_sub = tk.Listbox(fg, height=4, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_s_good_sub.pack(fill="x")

        fb = tk.LabelFrame(frame_files, text="HORŠÍ ZDROJ (Zdroj dabingu / titulků)", font=("Arial", 10, "bold"), padx=10, pady=4)
        fb.pack(side="right", fill="both", expand=True, padx=5)

        self.btn_s_bad = tk.Button(fb, text="2. Vybrat HORŠÍ film (Dabing)", command=self.load_single_bad, bg="#f2dede", font=("Arial", 9, "bold"))
        self.btn_s_bad.pack(fill="x", pady=2)

        self.var_s_chap_bad = tk.BooleanVar(value=False)
        tk.Checkbutton(fb, text="Ponechat KAPITOLY z tohoto souboru", variable=self.var_s_chap_bad).pack(anchor="w")

        tk.Label(fb, text="Zvuky k převodu a synchronizaci:").pack(anchor="w")
        self.lb_s_bad_aud = tk.Listbox(fb, height=4, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_s_bad_aud.pack(fill="x")

        tk.Label(fb, text="Titulky k převodu a synchronizaci:").pack(anchor="w")
        self.lb_s_bad_sub = tk.Listbox(fb, height=4, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_s_bad_sub.pack(fill="x")

        fs = tk.LabelFrame(self.tab_single, text="MOTOR ANALÝZY (Automatický výběr nejlepší společné stopy bez AD)", font=("Arial", 10, "bold"), padx=10, pady=6)
        fs.pack(fill="x", padx=15, pady=4)

        grid_f = tk.Frame(fs)
        grid_f.pack(fill="x")

        tk.Label(grid_f, text="Referenční zvuk KVALITNÍHO filmu:").grid(row=0, column=0, sticky="e", padx=5, pady=2)
        self.cb_s_good_ref = ttk.Combobox(grid_f, width=85, state="readonly")
        self.cb_s_good_ref.grid(row=0, column=1, sticky="w", pady=2)

        tk.Label(grid_f, text="Referenční zvuk HORŠÍHO filmu:").grid(row=1, column=0, sticky="e", padx=5, pady=2)
        self.cb_s_bad_ref = ttk.Combobox(grid_f, width=85, state="readonly")
        self.cb_s_bad_ref.grid(row=1, column=1, sticky="w", pady=2)

        tk.Label(grid_f, text="Počet bodů a režim radaru:").grid(row=2, column=0, sticky="e", padx=5, pady=4)
        sub_opts = tk.Frame(grid_f)
        sub_opts.grid(row=2, column=1, sticky="w", pady=4)

        self.cb_s_points = ttk.Combobox(sub_opts, values=[
            "5 bodů (Rychlá)",
            "10 bodů (Důkladná - Doporučeno)",
            "15 bodů (Extrémní)",
            "25 bodů (Paranoidní chirurg)"
        ], width=32, state="readonly")
        self.cb_s_points.current(1)
        self.cb_s_points.pack(side="left", padx=(0, 10))

        self.cb_s_mode = ttk.Combobox(sub_opts, values=[
            "Klasický + Doostření (Nejvyšší přesnost)",
            "Obálkový radar ruchů (Pro odlišné jazyky EN vs CZ)",
            "Optický radar střihů obrazu (Podle kamery - bez zvuku)"
        ], width=50, state="readonly")
        self.cb_s_mode.current(0)
        self.cb_s_mode.pack(side="left")

        self.create_postprocess_bar(self.tab_single)

        self.btn_s_start = tk.Button(self.tab_single, text="🚀 SPUSTIT INTELIGENTNÍ REMUX (1:1)", command=self.start_single_sync, bg="green", fg="white", font=("Arial", 11, "bold"), cursor="hand2", height=2)
        self.btn_s_start.pack(pady=6, ipadx=20)

    def load_single_good(self):
        path = filedialog.askopenfilename(title="Vyberte KVALITNÍ film", filetypes=[("MKV Video", "*.mkv"), ("Všechny soubory", "*.*")], parent=self.root)
        if path:
            self.s_file_good = path
            self.btn_s_good.config(text=f"Kvalitní: {os.path.basename(path)}")
            self.s_t_good = self.get_tracks(path)
            self.lb_s_good_aud.delete(0, tk.END)
            self.cb_s_good_ref['values'] = [t['label'] for t in self.s_t_good['audio']]
            for i, t in enumerate(self.s_t_good['audio']):
                self.lb_s_good_aud.insert(tk.END, t['label'])
                if not t.get('is_ad', 0):
                    self.lb_s_good_aud.select_set(i)
            self.lb_s_good_sub.delete(0, tk.END)
            for i, t in enumerate(self.s_t_good['subs']):
                self.lb_s_good_sub.insert(tk.END, t['label'])
                self.lb_s_good_sub.select_set(i)
            self.auto_select_single_refs()

    def load_single_bad(self):
        path = filedialog.askopenfilename(title="Vyberte HORŠÍ film (Dabing)", filetypes=[("MKV Video", "*.mkv"), ("Všechny soubory", "*.*")], parent=self.root)
        if path:
            self.s_file_bad = path
            self.btn_s_bad.config(text=f"Horší: {os.path.basename(path)}")
            self.s_t_bad = self.get_tracks(path)
            self.lb_s_bad_aud.delete(0, tk.END)
            self.cb_s_bad_ref['values'] = [t['label'] for t in self.s_t_bad['audio']]
            for i, t in enumerate(self.s_t_bad['audio']):
                self.lb_s_bad_aud.insert(tk.END, t['label'])
                if t['lang_raw'] in ['cze', 'slo'] and not t.get('is_ad', 0):
                    self.lb_s_bad_aud.select_set(i)
            self.lb_s_bad_sub.delete(0, tk.END)
            for i, t in enumerate(self.s_t_bad['subs']):
                self.lb_s_bad_sub.insert(tk.END, t['label'])
                if t['lang_raw'] in ['cze', 'slo']:
                    self.lb_s_bad_sub.select_set(i)
            self.auto_select_single_refs()

    def auto_select_single_refs(self):
        g_aud = self.s_t_good.get('audio', [])
        b_aud = self.s_t_bad.get('audio', [])
        if g_aud and not b_aud:
            self.cb_s_good_ref.current(0)
        elif b_aud and not g_aud:
            self.cb_s_bad_ref.current(0)
        elif g_aud and b_aud:
            gi, bi = auto_pick_reference_pair(g_aud, b_aud)
            self.cb_s_good_ref.current(gi)
            self.cb_s_bad_ref.current(bi)
            g_lang = g_aud[gi]['lang_raw'].upper()
            b_lang = b_aud[bi]['lang_raw'].upper()
            if g_lang == b_lang:
                self.log(f"🎯 Auto-Výběr stop: Nalezen společný jazyk [{g_lang}] (upřednostněna hlavní [DEFAULT] stopa s nejvyšším bitratem).")
            else:
                self.log(f"⚠️ Auto-Výběr stop: Soubory nemají společný jazyk ({g_lang} vs {b_lang}). Doporučuji Obálkový nebo Optický radar.")

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 2: DÁVKOVÁ SYNCHRONIZACE (SERIÁLY + ZAŠKRTÁVACÍ SOUHRN STOP)
    # -------------------------------------------------------------------------
    def build_tab_batch(self):
        self.batch_good_list = []
        self.batch_bad_list = []
        self.batch_status_map = {}
        self.batch_track_summary_state = {}

        top_bar = tk.Frame(self.tab_batch)
        top_bar.pack(fill="x", padx=10, pady=3)

        f_left_btns = tk.LabelFrame(top_bar, text="1. Kvalitní díly (Obraz)", padx=5, pady=3)
        f_left_btns.pack(side="left", fill="x", expand=True, padx=3)
        tk.Button(f_left_btns, text="➕ Soubory", command=self.batch_add_good_files, bg="#d9edf7").pack(side="left", padx=2)
        tk.Button(f_left_btns, text="📂 Složka", command=self.batch_add_good_folder, bg="#d9edf7").pack(side="left", padx=2)
        tk.Button(f_left_btns, text="🗑️ Vyčistit", command=self.batch_clear_good).pack(side="right", padx=2)

        f_mid_btns = tk.Frame(top_bar)
        f_mid_btns.pack(side="left", padx=3)
        tk.Button(f_mid_btns, text="🤖 Přepárovat\nSxxExx + Název", command=lambda: self.batch_auto_pair_sxxexx(silent=False), bg="#fcf8e3", font=("Arial", 8, "bold")).pack(pady=1)

        f_right_btns = tk.LabelFrame(top_bar, text="2. Dabované díly (Automatické párování + Prázdné sloty)", padx=5, pady=3)
        f_right_btns.pack(side="left", fill="x", expand=True, padx=3)
        tk.Button(f_right_btns, text="➕ Soubory", command=self.batch_add_bad_files, bg="#f2dede").pack(side="left", padx=2)
        tk.Button(f_right_btns, text="📂 Složka", command=self.batch_add_bad_folder, bg="#f2dede").pack(side="left", padx=2)
        tk.Button(f_right_btns, text="⏸️ Vložit PRÁZDNÝ SLOT", command=self.batch_insert_skip_slot, bg="#ffe699", font=("Arial", 8, "bold")).pack(side="left", padx=3)
        tk.Button(f_right_btns, text="⬆️", command=lambda: self.batch_move_bad(-1), width=3).pack(side="left", padx=1)
        tk.Button(f_right_btns, text="⬇️", command=lambda: self.batch_move_bad(1), width=3).pack(side="left", padx=1)
        tk.Button(f_right_btns, text="❌ Odebrat", command=self.batch_remove_selected_row).pack(side="left", padx=2)
        tk.Button(f_right_btns, text="🗑️ Vyčistit", command=self.batch_clear_bad).pack(side="right", padx=2)

        mid_pane = tk.PanedWindow(self.tab_batch, orient=tk.HORIZONTAL, sashrelief=tk.RAISED, sashwidth=5)
        mid_pane.pack(fill="both", expand=True, padx=10, pady=3)

        tree_frame = tk.LabelFrame(mid_pane, text="Spárované epizody v dávce", font=("Arial", 9, "bold"), padx=4, pady=4)
        cols = ("idx", "good", "bad", "status")
        self.batch_tree = ttk.Treeview(tree_frame, columns=cols, show="headings", height=7, selectmode="browse")
        self.batch_tree.heading("idx", text="#")
        self.batch_tree.heading("good", text="Kvalitní díl (Základ obrazu)")
        self.batch_tree.heading("bad", text="Přiřazený dabovaný díl")
        self.batch_tree.heading("status", text="Stav")

        self.batch_tree.column("idx", width=35, anchor="center")
        self.batch_tree.column("good", width=260, anchor="w")
        self.batch_tree.column("bad", width=260, anchor="w")
        self.batch_tree.column("status", width=130, anchor="center")

        sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.batch_tree.yview)
        self.batch_tree.configure(yscrollcommand=sb.set)
        self.batch_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        mid_pane.add(tree_frame, width=710)

        sum_frame = tk.LabelFrame(mid_pane, text="☑️ Souhrn stop v dávce (Kliknutím zaškrtnete/odškrtnete)", font=("Arial", 9, "bold"), padx=4, pady=4)
        sum_top = tk.Frame(sum_frame)
        sum_top.pack(fill="x", pady=1)
        tk.Button(sum_top, text="🔍 Načíst souhrn stop ze všech dílů", command=self.scan_batch_tracks_summary, bg="#d9edf7", font=("Arial", 8, "bold")).pack(side="left", padx=2)
        tk.Button(sum_top, text="☑️ Vše", command=lambda: self.toggle_all_summary_tracks(True)).pack(side="left", padx=2)
        tk.Button(sum_top, text="☐ Nic", command=lambda: self.toggle_all_summary_tracks(False)).pack(side="left", padx=2)

        scols = ("check", "sig", "count")
        self.summary_tree = ttk.Treeview(sum_frame, columns=scols, show="headings", height=6, selectmode="none")
        self.summary_tree.heading("check", text="Ponechat")
        self.summary_tree.heading("sig", text="Typ, Jazyk, [DEFAULT], Kodek a Název")
        self.summary_tree.heading("count", text="Výskyt")
        self.summary_tree.column("check", width=60, anchor="center")
        self.summary_tree.column("sig", width=250, anchor="w")
        self.summary_tree.column("count", width=70, anchor="center")
        self.summary_tree.bind("<ButtonRelease-1>", self.on_summary_tree_click)

        sb_sum = ttk.Scrollbar(sum_frame, orient="vertical", command=self.summary_tree.yview)
        self.summary_tree.configure(yscrollcommand=sb_sum.set)
        self.summary_tree.pack(side="left", fill="both", expand=True)
        sb_sum.pack(side="right", fill="y")
        mid_pane.add(sum_frame, width=410)

        rules_frame = tk.LabelFrame(self.tab_batch, text="⚙️ Výchozí pravidla výběru (pro předzaškrtnutí souhrnu stop)", font=("Arial", 9, "bold"), padx=8, pady=4)
        rules_frame.pack(fill="x", padx=12, pady=2)

        r_row1 = tk.Frame(rules_frame)
        r_row1.pack(fill="x", pady=1)
        tk.Checkbutton(r_row1, text="Z kvalitního ponechat ZVUKY", variable=self.batch_keep_g_aud).pack(side="left", padx=4)
        tk.Checkbutton(r_row1, text="Z kvalitního ponechat TITULKY", variable=self.batch_keep_g_sub).pack(side="left", padx=4)
        tk.Checkbutton(r_row1, text="Ponechat KAPITOLY", variable=self.batch_keep_g_chap).pack(side="left", padx=4)

        tk.Label(r_row1, text=" | Z dabingu zvuky:").pack(side="left", padx=2)
        tk.Entry(r_row1, textvariable=self.batch_bad_aud_langs, width=9).pack(side="left", padx=2)

        tk.Label(r_row1, text=" Titulky z dabingu:").pack(side="left", padx=2)
        tk.Entry(r_row1, textvariable=self.batch_bad_sub_langs, width=9).pack(side="left", padx=2)

        tk.Checkbutton(r_row1, text="Povolit FFmpeg změnu tempa", variable=self.batch_auto_stretch).pack(side="left", padx=6)
        tk.Checkbutton(r_row1, text="Auto-ořez přesahu (>2s)", variable=self.batch_auto_trim).pack(side="left", padx=4)

        self.create_postprocess_bar(self.tab_batch)

        r_row3 = tk.Frame(self.tab_batch)
        r_row3.pack(fill="x", padx=12, pady=3)
        tk.Label(r_row3, text="Výstupní složka:").pack(side="left", padx=4)
        self.batch_out_dir_var = tk.StringVar()
        tk.Entry(r_row3, textvariable=self.batch_out_dir_var, width=42).pack(side="left", padx=4)
        tk.Button(r_row3, text="Vybrat...", command=lambda: self.browse_dir_into(self.batch_out_dir_var)).pack(side="left", padx=2)

        tk.Button(r_row3, text="💾 Uložit frontu", command=self.batch_save_project, bg="#e6e6e6").pack(side="left", padx=(10, 2))
        tk.Button(r_row3, text="📂 Načíst frontu", command=self.batch_load_project, bg="#e6e6e6").pack(side="left", padx=2)

        self.btn_batch_start = tk.Button(r_row3, text="🚀 SPUSTIT DÁVKOVOU SYNCHRONIZACI", command=self.start_batch_sync, bg="green", fg="white", font=("Arial", 10, "bold"), cursor="hand2")
        self.btn_batch_start.pack(side="right", padx=6, ipadx=10, ipady=2)

    def scan_batch_tracks_summary(self):
        if not self.batch_good_list and not self.batch_bad_list:
            return

        def _scan():
            self.log("🔍 Skenuji stopy napříč díly v dávce pro vytvoření souhrnného přehledu...")
            counts = {}
            order_sigs = []

            aud_langs = [normalize_lang(x) for x in self.batch_bad_aud_langs.get().split(",") if x.strip()]
            sub_langs = [normalize_lang(x) for x in self.batch_bad_sub_langs.get().split(",") if x.strip()]

            n_total = max(len(self.batch_good_list), len(self.batch_bad_list))
            indices = list(range(n_total)) if n_total <= 25 else [int(x) for x in np.linspace(0, n_total - 1, 25)]

            for i in indices:
                if i < len(self.batch_good_list) and os.path.exists(self.batch_good_list[i]):
                    tg = self.get_tracks(self.batch_good_list[i])
                    for a in tg['audio']:
                        sig = make_track_signature("KVALITNÍ", "audio", a)
                        if sig not in counts:
                            counts[sig] = 0
                            order_sigs.append(sig)
                            if sig not in self.batch_track_summary_state:
                                self.batch_track_summary_state[sig] = (self.batch_keep_g_aud.get() and not a.get('is_ad', 0))
                        counts[sig] += 1
                    for s in tg['subs']:
                        sig = make_track_signature("KVALITNÍ", "subs", s)
                        if sig not in counts:
                            counts[sig] = 0
                            order_sigs.append(sig)
                            if sig not in self.batch_track_summary_state:
                                self.batch_track_summary_state[sig] = self.batch_keep_g_sub.get()
                        counts[sig] += 1

                if i < len(self.batch_bad_list) and self.batch_bad_list[i] != SKIP_SLOT_LABEL and os.path.exists(self.batch_bad_list[i]):
                    tb = self.get_tracks(self.batch_bad_list[i])
                    for a in tb['audio']:
                        sig = make_track_signature("DABING", "audio", a)
                        if sig not in counts:
                            counts[sig] = 0
                            order_sigs.append(sig)
                            if sig not in self.batch_track_summary_state:
                                self.batch_track_summary_state[sig] = ((a['lang_raw'] in aud_langs or "*" in self.batch_bad_aud_langs.get()) and not a.get('is_ad', 0))
                        counts[sig] += 1
                    for s in tb['subs']:
                        sig = make_track_signature("DABING", "subs", s)
                        if sig not in counts:
                            counts[sig] = 0
                            order_sigs.append(sig)
                            if sig not in self.batch_track_summary_state:
                                self.batch_track_summary_state[sig] = (s['lang_raw'] in sub_langs or "*" in self.batch_bad_sub_langs.get())
                        counts[sig] += 1

            self._SummaryCounts = (order_sigs, counts, len(indices))
            self.root.after(0, self.refresh_summary_tree)
            self.log(f"✅ Souhrn stop načten ({len(order_sigs)} typů stop).")

        threading.Thread(target=_scan, daemon=True).start()

    def refresh_summary_tree(self):
        self.summary_tree.delete(*self.summary_tree.get_children())
        if not hasattr(self, "_SummaryCounts"):
            return
        order_sigs, counts, sampled = self._SummaryCounts
        for sig in order_sigs:
            checked = self.batch_track_summary_state.get(sig, True)
            chk_str = "☑ ANO" if checked else "☐ NE"
            cnt_str = f"{counts[sig]}/{sampled}"
            self.summary_tree.insert("", tk.END, values=(chk_str, sig, cnt_str))

    def on_summary_tree_click(self, event):
        item = self.summary_tree.identify_row(event.y)
        if not item:
            return
        vals = self.summary_tree.item(item, "values")
        if not vals:
            return
        sig = vals[1]
        self.batch_track_summary_state[sig] = not self.batch_track_summary_state.get(sig, True)
        self.refresh_summary_tree()

    def toggle_all_summary_tracks(self, state):
        for k in list(self.batch_track_summary_state.keys()):
            self.batch_track_summary_state[k] = state
        self.refresh_summary_tree()

    def refresh_batch_tree(self, sel_idx=None):
        self.batch_tree.delete(*self.batch_tree.get_children())
        max_len = max(len(self.batch_good_list), len(self.batch_bad_list))
        for i in range(max_len):
            g_path = self.batch_good_list[i] if i < len(self.batch_good_list) else ""
            b_path = self.batch_bad_list[i] if i < len(self.batch_bad_list) else SKIP_SLOT_LABEL

            g_name = os.path.basename(g_path) if g_path else "--- CHYBÍ KVALITNÍ ZDROJ ---"
            b_name = os.path.basename(b_path) if (b_path and b_path != SKIP_SLOT_LABEL) else SKIP_SLOT_LABEL

            if i in self.batch_status_map:
                status = self.batch_status_map[i]
            elif not g_path or b_path == SKIP_SLOT_LABEL:
                status = "⏭️ Duplikát (Přeskočí se)" if (g_path and is_duplicate_filename(g_name)) else "⏭️ Přeskočí se"
            else:
                eg, eb = extract_episode_key(g_name), extract_episode_key(b_name)
                tg, tb = extract_clean_episode_title(g_name), extract_clean_episode_title(b_name)
                if eg and eb and eg == eb:
                    status = f"✅ S{eg[0]:02d}E{eg[1]:02d} sedí"
                elif tg and tb and (tg == tb or tg in tb or tb in tg):
                    status = "✅ Název dílu sedí"
                elif eg and eb and eg != eb:
                    status = f"⚠️ Pozor: S{eg[0]:02d}E{eg[1]:02d} vs S{eb[0]:02d}E{eb[1]:02d}"
                else:
                    status = "Připraveno"

            item_id = self.batch_tree.insert("", tk.END, values=(i + 1, g_name, b_name, status))
            if sel_idx is not None and i == sel_idx:
                self.batch_tree.selection_set(item_id)
                self.batch_tree.see(item_id)

    def batch_add_good_files(self):
        files = filedialog.askopenfilenames(title="Vyberte KVALITNÍ díly", filetypes=[("MKV Video", "*.mkv")])
        if files:
            self.batch_good_list.extend(sorted(files))
            if not self.batch_out_dir_var.get():
                self.batch_out_dir_var.set(os.path.join(os.path.dirname(files[0]), "SYNC_OUT"))
            if self.batch_bad_list:
                self.batch_auto_pair_sxxexx(silent=True)
            else:
                self.refresh_batch_tree()

    def batch_add_good_folder(self):
        folder = filedialog.askdirectory(title="Vyberte složku s KVALITNÍMI díly")
        if folder:
            files = sorted([str(p) for p in Path(folder).rglob("*.mkv")])
            self.batch_good_list.extend(files)
            if not self.batch_out_dir_var.get():
                self.batch_out_dir_var.set(os.path.join(folder, "SYNC_OUT"))
            if self.batch_bad_list:
                self.batch_auto_pair_sxxexx(silent=True)
            else:
                self.refresh_batch_tree()

    def batch_add_bad_files(self):
        files = filedialog.askopenfilenames(title="Vyberte DABOVANÉ díly", filetypes=[("MKV Video", "*.mkv")])
        if files:
            self.batch_bad_list.extend(sorted(files))
            if self.batch_good_list:
                self.batch_auto_pair_sxxexx(silent=True)
            else:
                self.refresh_batch_tree()

    def batch_add_bad_folder(self):
        folder = filedialog.askdirectory(title="Vyberte složku s DABOVANÝMI díly")
        if folder:
            files = sorted([str(p) for p in Path(folder).rglob("*.mkv")])
            self.batch_bad_list.extend(files)
            if self.batch_good_list:
                self.batch_auto_pair_sxxexx(silent=True)
            else:
                self.refresh_batch_tree()

    def batch_clear_good(self):
        self.batch_good_list.clear()
        self.batch_status_map.clear()
        self.refresh_batch_tree()

    def batch_clear_bad(self):
        self.batch_bad_list.clear()
        self.batch_status_map.clear()
        self.refresh_batch_tree()

    def get_selected_batch_index(self):
        sel = self.batch_tree.selection()
        if not sel:
            return None
        vals = self.batch_tree.item(sel[0], "values")
        return int(vals[0]) - 1

    def batch_insert_skip_slot(self):
        idx = self.get_selected_batch_index()
        self.batch_status_map.clear()
        if idx is None:
            self.batch_bad_list.append(SKIP_SLOT_LABEL)
            idx = len(self.batch_bad_list) - 1
        else:
            while len(self.batch_bad_list) < idx:
                self.batch_bad_list.append(SKIP_SLOT_LABEL)
            self.batch_bad_list.insert(idx, SKIP_SLOT_LABEL)
        self.refresh_batch_tree(idx)

    def batch_move_bad(self, direction):
        idx = self.get_selected_batch_index()
        if idx is None or idx >= len(self.batch_bad_list):
            return
        new_idx = idx + direction
        if 0 <= new_idx < len(self.batch_bad_list):
            self.batch_status_map.clear()
            self.batch_bad_list[idx], self.batch_bad_list[new_idx] = self.batch_bad_list[new_idx], self.batch_bad_list[idx]
            self.refresh_batch_tree(new_idx)

    def batch_remove_selected_row(self):
        idx = self.get_selected_batch_index()
        if idx is None:
            return
        self.batch_status_map.clear()
        if idx < len(self.batch_bad_list):
            self.batch_bad_list.pop(idx)
        self.refresh_batch_tree(min(idx, len(self.batch_bad_list) - 1) if self.batch_bad_list else None)

    def batch_auto_pair_sxxexx(self, silent=False):
        if not self.batch_good_list or not self.batch_bad_list:
            if not silent:
                messagebox.showinfo("Info", "Nejprve načtěte soubory do obou sloupců.", parent=self.root)
            return

        self.batch_status_map.clear()
        real_bad_files = [f for f in self.batch_bad_list if f != SKIP_SLOT_LABEL]
        bad_by_key, bad_by_title = {}, {}
        available_bad = set(real_bad_files)

        sorted_bad = sorted(real_bad_files, key=lambda x: (is_duplicate_filename(x), x))
        for f in sorted_bad:
            k = extract_episode_key(f)
            if k and k not in bad_by_key:
                bad_by_key[k] = f
            t = extract_clean_episode_title(f)
            if t and t not in bad_by_title:
                bad_by_title[t] = f

        new_bad_list = [SKIP_SLOT_LABEL] * len(self.batch_good_list)
        matched_count, dup_skipped = 0, 0

        for i, g_file in enumerate(self.batch_good_list):
            if is_duplicate_filename(g_file):
                dup_skipped += 1
                continue
            g_key = extract_episode_key(g_file)
            g_title = extract_clean_episode_title(g_file)

            if g_title and g_title in bad_by_title and bad_by_title[g_title] in available_bad:
                chosen = bad_by_title[g_title]
                new_bad_list[i] = chosen
                available_bad.remove(chosen)
                matched_count += 1
            elif g_key and g_key in bad_by_key and bad_by_key[g_key] in available_bad:
                chosen = bad_by_key[g_key]
                new_bad_list[i] = chosen
                available_bad.remove(chosen)
                matched_count += 1

        for i, g_file in enumerate(self.batch_good_list):
            if new_bad_list[i] != SKIP_SLOT_LABEL or is_duplicate_filename(g_file):
                continue
            g_title = extract_clean_episode_title(g_file)
            if not g_title:
                continue
            for b_f in list(available_bad):
                b_title = extract_clean_episode_title(b_f)
                if b_title and (g_title == b_title or (len(g_title) > 5 and g_title in b_title) or (len(b_title) > 5 and b_title in g_title)):
                    new_bad_list[i] = b_f
                    available_bad.remove(b_f)
                    matched_count += 1
                    break

        for leftover in sorted(available_bad):
            new_bad_list.append(leftover)

        self.batch_bad_list = new_bad_list
        self.refresh_batch_tree()
        self.scan_batch_tracks_summary()
        self.log(f"🤖 Automatické spárování: Spárováno {matched_count} z {len(self.batch_good_list)} dílů (přeskočeno duplikátů: {dup_skipped}).")

    def batch_save_project(self):
        if not self.batch_good_list and not self.batch_bad_list:
            return
        path = filedialog.asksaveasfilename(title="Uložit rozpracovanou dávku", defaultextension=".json", filetypes=[("JSON Projekt", "*.json")], parent=self.root)
        if path:
            data = {
                "good_list": self.batch_good_list,
                "bad_list": self.batch_bad_list,
                "status_map": {str(k): v for k, v in self.batch_status_map.items()},
                "track_summary_state": self.batch_track_summary_state,
                "out_dir": self.batch_out_dir_var.get()
            }
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            self.log(f"💾 Fronta dávky uložena do: {os.path.basename(path)}")

    def batch_load_project(self):
        path = filedialog.askopenfilename(title="Načíst rozpracovanou dávku", filetypes=[("JSON Projekt", "*.json")], parent=self.root)
        if path and os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.batch_good_list = data.get("good_list", [])
            self.batch_bad_list = data.get("bad_list", [])
            self.batch_status_map = {int(k): v for k, v in data.get("status_map", {}).items()}
            self.batch_track_summary_state = data.get("track_summary_state", {})
            if data.get("out_dir"):
                self.batch_out_dir_var.set(data["out_dir"])
            self.refresh_batch_tree()
            self.scan_batch_tracks_summary()
            self.log(f"📂 Fronta dávky načtena ze souboru: {os.path.basename(path)}")

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 3: MANUÁLNÍ CHIRURG + KALKULAČKA ZE STŘIHŮ
    # -------------------------------------------------------------------------
    def build_tab_manual(self):
        self.m_file_good, self.m_file_bad = "", ""
        self.m_t_good = {"audio": [], "subs": [], "mkv_v": [0]}
        self.m_t_bad = {"audio": [], "subs": [], "mkv_v": [0]}

        frame_files = tk.Frame(self.tab_manual)
        frame_files.pack(fill="x", padx=10, pady=3)

        fg = tk.LabelFrame(frame_files, text="KVALITNÍ ZDROJ (Základ obrazu - vidíte [DEFAULT])", font=("Arial", 9, "bold"), padx=8, pady=3)
        fg.pack(side="left", fill="both", expand=True, padx=4)
        self.btn_m_good = tk.Button(fg, text="1. Vybrat KVALITNÍ film", command=self.load_manual_good, bg="#d9edf7")
        self.btn_m_good.pack(fill="x", pady=2)
        self.var_m_chap_good = tk.BooleanVar(value=True)
        tk.Checkbutton(fg, text="Ponechat KAPITOLY", variable=self.var_m_chap_good).pack(anchor="w")
        self.lb_m_good_aud = tk.Listbox(fg, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_m_good_aud.pack(fill="x", pady=1)
        self.lb_m_good_sub = tk.Listbox(fg, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_m_good_sub.pack(fill="x", pady=1)

        fb = tk.LabelFrame(frame_files, text="ZDROJ DABINGU (Zpožďovaný soubor)", font=("Arial", 9, "bold"), padx=8, pady=3)
        fb.pack(side="right", fill="both", expand=True, padx=4)
        self.btn_m_bad = tk.Button(fb, text="2. Vybrat HORŠÍ film (Dabing)", command=self.load_manual_bad, bg="#f2dede")
        self.btn_m_bad.pack(fill="x", pady=2)
        self.var_m_chap_bad = tk.BooleanVar(value=False)
        tk.Checkbutton(fb, text="Ponechat KAPITOLY", variable=self.var_m_chap_bad).pack(anchor="w")
        self.lb_m_bad_aud = tk.Listbox(fb, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_m_bad_aud.pack(fill="x", pady=1)
        self.lb_m_bad_sub = tk.Listbox(fb, height=3, selectmode=tk.EXTENDED, exportselection=False)
        self.lb_m_bad_sub.pack(fill="x", pady=1)

        f_calc = tk.LabelFrame(self.tab_manual, text="🧮 KALKULAČKA ZE STŘIHU OBRAZU (Časy stejného momentu z přehrávače - HH:MM:SS.mmm nebo sekundy)", font=("Arial", 9, "bold"), padx=10, pady=4)
        f_calc.pack(fill="x", padx=14, pady=3)

        tk.Label(f_calc, text="Bod 1 (začátek filmu) -> Čas v KVALITNÍM:").grid(row=0, column=0, sticky="e", padx=4, pady=2)
        self.ent_c_g1 = tk.Entry(f_calc, width=15)
        self.ent_c_g1.insert(0, "00:05:00.000")
        self.ent_c_g1.grid(row=0, column=1, padx=4, pady=2)

        tk.Label(f_calc, text="Čas v DABINGU:").grid(row=0, column=2, sticky="e", padx=4, pady=2)
        self.ent_c_b1 = tk.Entry(f_calc, width=15)
        self.ent_c_b1.insert(0, "00:05:00.000")
        self.ent_c_b1.grid(row=0, column=3, padx=4, pady=2)

        tk.Button(f_calc, text="⚡ Spočítat posun z 1 bodu", command=self.calc_from_one_point, bg="#d9edf7").grid(row=0, column=4, padx=8, pady=2)

        tk.Label(f_calc, text="Bod 2 (konec filmu pro tempo) -> KVALITNÍ:").grid(row=1, column=0, sticky="e", padx=4, pady=2)
        self.ent_c_g2 = tk.Entry(f_calc, width=15)
        self.ent_c_g2.grid(row=1, column=1, padx=4, pady=2)

        tk.Label(f_calc, text="Čas v DABINGU:").grid(row=1, column=2, sticky="e", padx=4, pady=2)
        self.ent_c_b2 = tk.Entry(f_calc, width=15)
        self.ent_c_b2.grid(row=1, column=3, padx=4, pady=2)

        tk.Button(f_calc, text="🔥 Spočítat POSUN i TEMPO ze 2 bodů", command=self.calc_from_two_points, bg="#fcf8e3").grid(row=1, column=4, padx=8, pady=2)

        f_man = tk.LabelFrame(self.tab_manual, text="MANUÁLNÍ PARAMETRY CHIRURGA", font=("Arial", 9, "bold"), padx=10, pady=4)
        f_man.pack(fill="x", padx=14, pady=3)

        tk.Label(f_man, text="Posun zvuku v milisekundách (1 s = 1000 ms):").grid(row=0, column=0, sticky="e", pady=2)
        self.ent_m_delay = tk.Entry(f_man, width=15, font=("Arial", 10, "bold"))
        self.ent_m_delay.insert(0, "0")
        self.ent_m_delay.grid(row=0, column=1, sticky="w", padx=8)
        tk.Label(f_man, text="(Kladné = zpozdit dabing, Záporné = posunout dabing dopředu)").grid(row=0, column=2, sticky="w")

        tk.Label(f_man, text="Původní FPS (Snímkování dabingu):").grid(row=1, column=0, sticky="e", pady=2)
        self.ent_m_fps_src = tk.Entry(f_man, width=15, font=("Arial", 10))
        self.ent_m_fps_src.insert(0, "25.000")
        self.ent_m_fps_src.grid(row=1, column=1, sticky="w", padx=8)

        tk.Label(f_man, text="Cílové FPS (Snímkování kvalitního obrazu):").grid(row=2, column=0, sticky="e", pady=2)
        self.ent_m_fps_tgt = tk.Entry(f_man, width=15, font=("Arial", 10))
        self.ent_m_fps_tgt.insert(0, "23.976")
        self.ent_m_fps_tgt.grid(row=2, column=1, sticky="w", padx=8)

        tk.Button(f_man, text="👁️ Zkusit najít posun Optickým radarem střihů v obraze", command=self.run_optical_helper_for_manual, bg="#e6ccff").grid(row=1, column=2, rowspan=2, padx=10, sticky="w")

        self.create_postprocess_bar(self.tab_manual)

        self.btn_m_start = tk.Button(self.tab_manual, text="🚀 SPUSTIT MANUÁLNÍHO CHIRURGA", command=self.start_manual_sync, bg="green", fg="white", font=("Arial", 11, "bold"), cursor="hand2")
        self.btn_m_start.pack(pady=4, ipadx=15, ipady=2)

    def load_manual_good(self):
        path = filedialog.askopenfilename(title="Vyberte KVALITNÍ film", filetypes=[("MKV Video", "*.mkv"), ("Všechny soubory", "*.*")], parent=self.root)
        if path:
            self.m_file_good = path
            self.btn_m_good.config(text=f"Kvalitní: {os.path.basename(path)}")
            self.m_t_good = self.get_tracks(path)
            self.lb_m_good_aud.delete(0, tk.END)
            for i, t in enumerate(self.m_t_good['audio']):
                self.lb_m_good_aud.insert(tk.END, t['label'])
                if not t.get('is_ad', 0):
                    self.lb_m_good_aud.select_set(i)
            self.lb_m_good_sub.delete(0, tk.END)
            for i, t in enumerate(self.m_t_good['subs']):
                self.lb_m_good_sub.insert(tk.END, t['label'])
                self.lb_m_good_sub.select_set(i)
            fps = self.get_video_fps(path)
            if fps:
                self.ent_m_fps_tgt.delete(0, tk.END)
                self.ent_m_fps_tgt.insert(0, f"{fps:.3f}")
                self.log(f"🎬 Chirurg: Detekováno cílové FPS (Kvalitní zdroj): {fps:.3f}")

    def load_manual_bad(self):
        path = filedialog.askopenfilename(title="Vyberte ZDROJ DABINGU", filetypes=[("MKV Video", "*.mkv"), ("Všechny soubory", "*.*")], parent=self.root)
        if path:
            self.m_file_bad = path
            self.btn_m_bad.config(text=f"Dabing: {os.path.basename(path)}")
            self.m_t_bad = self.get_tracks(path)
            self.lb_m_bad_aud.delete(0, tk.END)
            for i, t in enumerate(self.m_t_bad['audio']):
                self.lb_m_bad_aud.insert(tk.END, t['label'])
                if t['lang_raw'] in ['cze', 'slo'] and not t.get('is_ad', 0):
                    self.lb_m_bad_aud.select_set(i)
            self.lb_m_bad_sub.delete(0, tk.END)
            for i, t in enumerate(self.m_t_bad['subs']):
                self.lb_m_bad_sub.insert(tk.END, t['label'])
                if t['lang_raw'] in ['cze', 'slo']:
                    self.lb_m_bad_sub.select_set(i)
            fps = self.get_video_fps(path)
            if fps:
                self.ent_m_fps_src.delete(0, tk.END)
                self.ent_m_fps_src.insert(0, f"{fps:.3f}")
                self.log(f"📼 Chirurg: Detekováno původní FPS (Zdroj dabingu): {fps:.3f}")

    def calc_from_one_point(self):
        tg1 = parse_timecode_to_sec(self.ent_c_g1.get())
        tb1 = parse_timecode_to_sec(self.ent_c_b1.get())
        fps_src = safe_float(self.ent_m_fps_src.get(), 25.0)
        fps_tgt = safe_float(self.ent_m_fps_tgt.get(), 23.976)
        if tg1 is None or tb1 is None or fps_src <= 0 or fps_tgt <= 0:
            messagebox.showerror("Chyba", "Zadejte platné časy Bodu 1 a platná FPS.", parent=self.root)
            return
        tempo = fps_tgt / fps_src
        delay_sec = tg1 - (tb1 / tempo)
        delay_ms = int(round(delay_sec * 1000))
        self.ent_m_delay.delete(0, tk.END)
        self.ent_m_delay.insert(0, str(delay_ms))
        self.log(f"🧮 Kalkulačka (1 bod): Vypočítán přesný počáteční posun: {delay_ms} ms.")

    def calc_from_two_points(self):
        tg1 = parse_timecode_to_sec(self.ent_c_g1.get())
        tb1 = parse_timecode_to_sec(self.ent_c_b1.get())
        tg2 = parse_timecode_to_sec(self.ent_c_g2.get())
        tb2 = parse_timecode_to_sec(self.ent_c_b2.get())
        if None in (tg1, tb1, tg2, tb2) or abs(tg2 - tg1) < 10 or abs(tb2 - tb1) < 10:
            messagebox.showerror("Chyba", "Zadejte platné časy pro Bod 1 i Bod 2 (s rozestupem alespoň 10 s).", parent=self.root)
            return
        tempo = (tb2 - tb1) / (tg2 - tg1)
        delay_sec = tg1 - (tb1 / tempo)
        delay_ms = int(round(delay_sec * 1000))
        fps_tgt = safe_float(self.ent_m_fps_tgt.get(), 23.976)
        fps_src = fps_tgt / tempo

        self.ent_m_fps_src.delete(0, tk.END)
        self.ent_m_fps_src.insert(0, f"{fps_src:.4f}")
        self.ent_m_delay.delete(0, tk.END)
        self.ent_m_delay.insert(0, str(delay_ms))
        self.log(f"🔥 Kalkulačka (2 body): Vypočítáno tempo={tempo:.6f} a počáteční posun: {delay_ms} ms.")

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 4: AUTO FORCED PGS MUXER (BDSup2Sub)
    # -------------------------------------------------------------------------
    def build_tab_forced(self):
        f_info = tk.LabelFrame(self.tab_forced, text="🔎 Automatická extrakce a muxování CZ PGS Forced titulků (Multi-Track Scan)", font=("Arial", 10, "bold"), padx=15, pady=15)
        f_info.pack(fill="x", padx=15, pady=15)

        tk.Label(f_info, text="Prohledá všechny české PGS titulkové stopy v MKV souboru pomocí BDSup2Sub.jar (--forced-only).\nPřed extrakcí provede kontrolu duplicity (zda už v souboru CZ Forced stopa není) a vypíše kompletní průběh do konzole.", justify="left").pack(anchor="w", pady=5)

        btn_row = tk.Frame(f_info)
        btn_row.pack(fill="x", pady=10)
        tk.Button(btn_row, text="📄 Zpracovat JEDEN SOUBOR (.mkv)", command=self.forced_process_single, bg="#d9edf7", font=("Arial", 10, "bold"), width=35, height=2).pack(side="left", padx=10)
        tk.Button(btn_row, text="📂 Zpracovat celou SLOŽKU (Dávka)", command=self.forced_process_folder, bg="#fcf8e3", font=("Arial", 10, "bold"), width=35, height=2).pack(side="left", padx=10)

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 5: PŘEVOD ASS/SSA NA SRT & DEDUPLIKACE
    # -------------------------------------------------------------------------
    def build_tab_ass2srt(self):
        f_ass = tk.LabelFrame(self.tab_ass2srt, text="📝 Samostatný převod ASS/SSA titulků na čisté SRT a obsahová deduplikace", font=("Arial", 10, "bold"), padx=15, pady=15)
        f_ass.pack(fill="x", padx=15, pady=15)

        tk.Label(
            f_ass,
            text="1. Najde v MKV všechny titulkové stopy formátu ASS/SSA a převede je na čisté SRT (odstraní vektorové kreslení {\\p1} i tagy {\\...}).\n"
                 "2. Před vložením zkontroluje obsahový otisk všech titulků – pokud už v souboru identické SRT existuje, duplikát nevytvoří.\n"
                 "3. Volitelně odstraní přibalené fonty (--no-attachments) a vyčistí duplicitní titulky se shodným obsahem.",
            justify="left"
        ).pack(anchor="w", pady=5)

        t_row = tk.Frame(f_ass)
        t_row.pack(fill="x", pady=8)
        tk.Label(t_row, text="Cíl (Soubor nebo složka):").pack(side="left", padx=5)
        self.ass_target_var = tk.StringVar()
        tk.Entry(t_row, textvariable=self.ass_target_var, width=65).pack(side="left", padx=5, fill="x", expand=True)
        tk.Button(t_row, text="Vybrat Soubor", command=lambda: self.cleaner_browse_into(self.ass_target_var, True)).pack(side="left", padx=3)
        tk.Button(t_row, text="Vybrat Složku", command=lambda: self.cleaner_browse_into(self.ass_target_var, False)).pack(side="left", padx=3)

        opt_row = tk.Frame(f_ass)
        opt_row.pack(fill="x", pady=4)
        tk.Checkbutton(opt_row, text="Při převodu ASS na SRT odstranit z MKV přibalené fonty (--no-attachments)", variable=self.ass_remove_fonts, command=self.save_config).pack(side="left", padx=5)

        btn_row = tk.Frame(f_ass)
        btn_row.pack(fill="x", pady=10)
        self.btn_ass_start = tk.Button(btn_row, text="📝 PŘEVÉST ASS/SSA NA SRT (+ DEDUPLIKACE)", command=lambda: self.start_ass_or_dedup_pipeline(do_ass=True, do_dedup=True), bg="green", fg="white", font=("Arial", 10, "bold"), height=2)
        self.btn_ass_start.pack(side="left", padx=8, expand=True, fill="x")

        self.btn_dedup_only = tk.Button(btn_row, text="🛡️ POUZE ZKONTROLOVAT A ODSTRANIT DUPLICITNÍ TITULKY", command=lambda: self.start_ass_or_dedup_pipeline(do_ass=False, do_dedup=True), bg="#d9edf7", font=("Arial", 10, "bold"), height=2)
        self.btn_dedup_only.pack(side="left", padx=8, expand=True, fill="x")

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 6: 🧼 ČISTIČ BORDELU (METADATA, PŘÍLOHY, DEFAULT), AC3 FALLBACK & INTEGRITA
    # -------------------------------------------------------------------------
    def build_tab_junk(self):
        f_junk = tk.LabelFrame(self.tab_junk, text="🧼 Hromadný Čistič Bordelu (In-Place mkvpropedit), Generátor AC3/EAC3 Fallbacku & Kontrola Integrity", font=("Arial", 10, "bold"), padx=15, pady=15)
        f_junk.pack(fill="x", padx=15, pady=15)

        tk.Label(
            f_junk,
            text="• Bleskový In-Place čistič (mkvpropedit - 0,1s na soubor bez přepisování dat): Smaže globální Title v hlavičce (reklamy), vymaže XML tagy,\n"
                 "  odstraní přibalené obrázky (cover.jpg, .png), NFO a nepotřebné fonty (pokud soubor neobsahuje ASS/SSA) a volitelně vypne Default příznaky.\n"
                 "• Generátor AC3/EAC3 Fallbacku: Vytvoří kompatibilní 5.1 stopu (640k AC3 / 480k EAC3 / 448k AC3) z bezztrátového audia (TrueHD, DTS-HD MA, FLAC, PCM).\n"
                 "• Kontrola integrity (Stream Contract Verifier): Ověří čitelnost videa, počet zvukových stop a délku souborů v celé složce.",
            justify="left"
        ).pack(anchor="w", pady=5)

        t_row = tk.Frame(f_junk)
        t_row.pack(fill="x", pady=8)
        tk.Label(t_row, text="Cíl (Soubor nebo celá složka filmů/seriálů):").pack(side="left", padx=5)
        self.junk_target_var = tk.StringVar()
        tk.Entry(t_row, textvariable=self.junk_target_var, width=60).pack(side="left", padx=5, fill="x", expand=True)
        tk.Button(t_row, text="Vybrat Soubor", command=lambda: self.cleaner_browse_into(self.junk_target_var, True)).pack(side="left", padx=3)
        tk.Button(t_row, text="Vybrat Složku", command=lambda: self.cleaner_browse_into(self.junk_target_var, False)).pack(side="left", padx=3)

        chk_row = tk.LabelFrame(f_junk, text="Volby pro Bleskový čistič hlaviček a příloh (mkvpropedit)", padx=10, pady=6)
        chk_row.pack(fill="x", pady=6)
        tk.Checkbutton(chk_row, text="Smazat globální Title v hlavičce MKV", variable=self.junk_clear_title, command=self.save_config).pack(side="left", padx=6)
        tk.Checkbutton(chk_row, text="Smazat XML Tagy (--tags all:)", variable=self.junk_clear_tags, command=self.save_config).pack(side="left", padx=6)
        tk.Checkbutton(chk_row, text="Smazat přílohy (obrázky, covery, nepotřebné fonty)", variable=self.junk_clear_attachments, command=self.save_config).pack(side="left", padx=6)
        tk.Checkbutton(chk_row, text="Vypnout příznak Default u všech zvuků a titulků", variable=self.junk_clear_default_flags, command=self.save_config).pack(side="left", padx=6)

        ac3_row = tk.Frame(f_junk)
        ac3_row.pack(fill="x", pady=4)
        tk.Label(ac3_row, text="Kvalita a formát pro generování AC3/EAC3 fallback stopy z bezztrátového audia:").pack(side="left", padx=5)
        cb_fb = ttk.Combobox(ac3_row, textvariable=self.ac3_fallback_mode, values=["640k (AC3)", "480k (EAC3)", "448k (AC3)"], width=15, state="readonly")
        cb_fb.pack(side="left", padx=5)
        cb_fb.bind("<<ComboboxSelected>>", self.save_config)

        btn_row = tk.Frame(f_junk)
        btn_row.pack(fill="x", pady=10)
        self.btn_junk_clean = tk.Button(btn_row, text="🧼 SPUSTIT BLESKOVÝ ČISTIČ BORDELU (IN-PLACE)", command=lambda: self.start_junk_pipeline(do_clean=True, do_ac3=False, do_verify=False), bg="green", fg="white", font=("Arial", 9, "bold"), height=2)
        self.btn_junk_clean.pack(side="left", padx=5, expand=True, fill="x")

        self.btn_junk_ac3 = tk.Button(btn_row, text="🔊 VYGENEROVAT AC3/EAC3 FALLBACK STOPY", command=lambda: self.start_junk_pipeline(do_clean=False, do_ac3=True, do_verify=True), bg="#fcf8e3", font=("Arial", 9, "bold"), height=2)
        self.btn_junk_ac3.pack(side="left", padx=5, expand=True, fill="x")

        self.btn_junk_verify = tk.Button(btn_row, text="✅ ZKONTROLOVAT INTEGRITU SOUBORŮ", command=lambda: self.start_junk_pipeline(do_clean=False, do_ac3=False, do_verify=True), bg="#d9edf7", font=("Arial", 9, "bold"), height=2)
        self.btn_junk_verify.pack(side="left", padx=5, expand=True, fill="x")

    def start_junk_pipeline(self, do_clean=True, do_ac3=False, do_verify=False):
        target = self.junk_target_var.get().strip()
        if not target or not os.path.exists(target):
            messagebox.showerror("Chyba", "Zvolte platný soubor nebo složku!", parent=self.root)
            return
        self.save_config()
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_junk_clean.config(state="disabled")
        self.btn_junk_ac3.config(state="disabled")
        self.btn_junk_verify.config(state="disabled")

        def _worker():
            try:
                files = [target] if (os.path.isfile(target) and target.lower().endswith('.mkv')) else sorted([str(p) for p in Path(target).rglob("*.mkv")])
                total = len(files)
                for i, f in enumerate(files, 1):
                    if self.cancel_flag:
                        raise CancelException()
                    self.progress_var.set(((i - 1) / max(1, total)) * 100)
                    if do_clean:
                        self.clean_junk_in_mkv(
                            f,
                            clear_title=self.junk_clear_title.get(),
                            clear_tags=self.junk_clear_tags.get(),
                            clear_attachments=self.junk_clear_attachments.get(),
                            clear_default_flags=self.junk_clear_default_flags.get()
                        )
                    if do_ac3:
                        self.generate_ac3_fallback_in_mkv(f)
                    if do_verify:
                        self.verify_mkv_integrity(f)
                self.progress_var.set(100)
                self.log("\n🏁 Hromadná operace dokončena.")
            except CancelException:
                self.log("🛑 Operace přerušena.")
            finally:
                self.root.after(0, lambda: self.btn_junk_clean.config(state="normal"))
                self.root.after(0, lambda: self.btn_junk_ac3.config(state="normal"))
                self.root.after(0, lambda: self.btn_junk_verify.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_worker, daemon=True).start()

    def cleaner_browse_into(self, var, is_file):
        p = filedialog.askopenfilename(title="Vyberte MKV soubor", filetypes=[("MKV Video", "*.mkv")]) if is_file else filedialog.askdirectory(title="Vyberte složku s MKV soubory")
        if p:
            var.set(os.path.normpath(p))

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 7: ČISTIČ PRÁZDNÝCH TITULKŮ
    # -------------------------------------------------------------------------
    def build_tab_cleaner(self):
        f_clean = tk.LabelFrame(self.tab_cleaner, text="🧹 Chytrý čistič prázdných MKV titulků (SRT / ASS / SSA / PGS / VobSub)", font=("Arial", 10, "bold"), padx=15, pady=15)
        f_clean.pack(fill="x", padx=15, pady=15)

        tk.Label(f_clean, text="Analyzuje textové i bitmapové titulky v MKV souborech. Odhalí stopy s nulovou velikostí i stopy obsahující\npouze neviditelné znaky, prázdné HTML/ASS tagy nebo časové kódy bez textu a bezztrátově je odstraní.", justify="left").pack(anchor="w", pady=5)

        t_row = tk.Frame(f_clean)
        t_row.pack(fill="x", pady=10)
        tk.Label(t_row, text="Cíl (Soubor nebo složka):").pack(side="left", padx=5)
        self.cleaner_target_var = tk.StringVar()
        tk.Entry(t_row, textvariable=self.cleaner_target_var, width=65).pack(side="left", padx=5, fill="x", expand=True)
        tk.Button(t_row, text="Vybrat Soubor", command=lambda: self.cleaner_browse_into(self.cleaner_target_var, True)).pack(side="left", padx=3)
        tk.Button(t_row, text="Vybrat Složku", command=lambda: self.cleaner_browse_into(self.cleaner_target_var, False)).pack(side="left", padx=3)

        self.btn_cleaner_start = tk.Button(f_clean, text="▶ SPUSTIT ANALÝZU A ČIŠTĚNÍ PRÁZDNÝCH TITULKŮ", command=self.start_cleaner_pipeline, bg="green", fg="white", font=("Arial", 10, "bold"), height=2)
        self.btn_cleaner_start.pack(pady=10, ipadx=20)

    # -------------------------------------------------------------------------
    # ZÁLOŽKA 8: CESTY A NASTAVENÍ
    # -------------------------------------------------------------------------
    def build_tab_settings(self):
        fs = tk.LabelFrame(self.tab_settings, text="⚙️ Cesty k externím nástrojům (Automaticky ukládáno do trackforge_config.json)", font=("Arial", 10, "bold"), padx=15, pady=15)
        fs.pack(fill="x", padx=15, pady=15)

        items = [
            ("FFmpeg spustitelný soubor:", self.ffmpeg_var, True),
            ("FFprobe spustitelný soubor:", self.ffprobe_var, True),
            ("MKVMerge (MKVToolNix):", self.mkvmerge_var, True),
            ("MKVExtract (MKVToolNix):", self.mkvextract_var, True),
            ("MKVPropEdit (MKVToolNix - In-Place čistič):", self.mkvpropedit_var, True),
            ("Cesta k BDSup2Sub.jar:", self.bdsup2sub_var, True),
            ("Lokální TEMP složka (rychlý disk):", self.temp_dir_var, False)
        ]

        for row_idx, (label_txt, var, is_file) in enumerate(items):
            tk.Label(fs, text=label_txt).grid(row=row_idx, column=0, sticky="e", padx=5, pady=5)
            tk.Entry(fs, textvariable=var, width=70).grid(row=row_idx, column=1, padx=5, pady=5, sticky="ew")
            if is_file:
                tk.Button(fs, text="Procházet...", command=lambda v=var: self.browse_file_into(v)).grid(row=row_idx, column=2, padx=5)
            else:
                tk.Button(fs, text="Vybrat složku...", command=lambda v=var: self.browse_dir_into(v)).grid(row=row_idx, column=2, padx=5)

        fs.columnconfigure(1, weight=1)
        tk.Button(fs, text="💾 Uložit nastavení nyní", command=self.save_config_with_feedback, bg="#d9edf7", font=("Arial", 10, "bold")).grid(row=len(items), column=1, pady=12)

    def browse_file_into(self, var):
        p = filedialog.askopenfilename()
        if p:
            var.set(os.path.normpath(p))
            self.save_config()

    def browse_dir_into(self, var):
        p = filedialog.askdirectory()
        if p:
            var.set(os.path.normpath(p))
            self.save_config()

    def save_config_with_feedback(self):
        self.save_config()
        self.log("💾 Nastavení a cesty byly úspěšně uloženy do trackforge_config.json.")

    # =========================================================================
    # OBSAHOVÁ DEDUPLIKACE TITULKŮ & PŘEVOD ASS/SSA NA SRT
    # =========================================================================
    def compute_subtitle_fingerprint(self, file_path, stream_idx, codec_name, lang_raw, forced_flag):
        c = codec_name.lower()
        if any(x in c for x in ['srt', 'subrip', 'ass', 'ssa', 'text', 'utf8']):
            cmd = [self.ffmpeg_var.get(), '-v', 'quiet', '-i', file_path, '-map', f'0:{stream_idx}', '-f', 'srt', '-']
            res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
            norm_lines = []
            for line in res.stdout.splitlines():
                line = line.strip()
                if not line or re.match(r'^\d+$', line) or re.match(r'^\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->', line):
                    continue
                if re.search(r'\{\\p[1-9]\d*\}', line):
                    continue
                line = re.sub(r'<[^>]+>', '', line)
                line = re.sub(r'\{[^}]*\}', '', line)
                line = re.sub(r'^\s*m\s+-?\d+(\.\d+)?\s+-?\d+(\.\d+)?\s+[lbspc]\s+.*$', '', line)
                line = re.sub(r'\s+', ' ', line).strip().lower()
                if line:
                    norm_lines.append(line)
            joined = "\n".join(norm_lines)
            if not joined:
                return f"EMPTY_TEXT_{stream_idx}"
            h = hashlib.md5(joined.encode('utf-8')).hexdigest()
            return f"TEXT|{lang_raw}|F:{int(bool(forced_flag))}|{h}"
        else:
            cmd = [
                self.ffprobe_var.get(), '-v', 'error', '-select_streams', f'{stream_idx}',
                '-show_entries', 'packet=size', '-of', 'default=noprint_wrappers=1:nokey=1', file_path
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
            sizes = [int(x.strip()) for x in res.stdout.splitlines() if x.strip().isdigit()]
            if not sizes:
                return f"EMPTY_BITMAP_{stream_idx}"
            return f"BITMAP|{lang_raw}|F:{int(bool(forced_flag))}|CNT:{len(sizes)}|SUM:{sum(sizes)}"

    def compute_srt_file_fingerprint(self, srt_path, lang_raw, forced_flag):
        norm_lines = []
        try:
            with open(srt_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line or re.match(r'^\d+$', line) or re.match(r'^\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->', line):
                        continue
                    line = re.sub(r'<[^>]+>', '', line)
                    line = re.sub(r'\{[^}]*\}', '', line)
                    line = re.sub(r'\s+', ' ', line).strip().lower()
                    if line:
                        norm_lines.append(line)
        except Exception:
            pass
        joined = "\n".join(norm_lines)
        h = hashlib.md5(joined.encode('utf-8')).hexdigest() if joined else "EMPTY"
        return f"TEXT|{lang_raw}|F:{int(bool(forced_flag))}|{h}"

    def deduplicate_subtitles_in_mkv(self, file_path):
        self.log(f"\n🛡️ Kontrola duplicity titulků: {os.path.basename(file_path)}")
        cmd = [self.ffprobe_var.get(), '-v', 'quiet', '-print_format', 'json', '-show_streams', file_path]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
        if res.returncode != 0:
            return
        streams = json.loads(res.stdout).get('streams', [])
        sub_streams = [s for s in streams if s.get('codec_type') == 'subtitle']
        if len(sub_streams) <= 1:
            self.log("   ╰─ Soubor obsahuje nejvýše 1 titulkovou stopu (žádné duplikáty).")
            return

        seen_fingerprints = {}
        to_remove = []

        sorted_subs = sorted(sub_streams, key=lambda s: (1 if s.get('codec_name', '').lower() in ['ass', 'ssa'] else 0, s['index']))

        for s in sorted_subs:
            if self.cancel_flag:
                raise CancelException()
            idx = s['index']
            codec = s.get('codec_name', '')
            tags = {k.lower(): v for k, v in s.get('tags', {}).items()}
            lang = normalize_lang(tags.get('language', 'und'))
            title = tags.get('title', '')
            forced = s.get('disposition', {}).get('forced', 0) or (1 if 'forced' in title.lower() else 0)

            fp = self.compute_subtitle_fingerprint(file_path, idx, codec, lang, forced)
            if fp.startswith("EMPTY_"):
                continue

            if fp in seen_fingerprints:
                kept_idx = seen_fingerprints[fp]
                self.log(f"   ❌ [DUPLIKÁT] Stopa {idx} ({lang.upper()} {codec}) má identický obsah jako stopa {kept_idx} -> Bude odstraněna.")
                to_remove.append(idx)
            else:
                seen_fingerprints[fp] = idx

        if to_remove:
            # Remux přes mkvmerge (dříve FFmpeg, který z obrázkových příloh vyráběl video stopy V_MJPEG)
            id_map = self.ffprobe_sub_index_to_mkv_id(file_path)
            if id_map is None or any(i not in id_map for i in to_remove):
                self.log("   ⚠️ Nelze spárovat titulkové stopy ffprobe a mkvmerge, deduplikaci přeskakuji (soubor beze změny).")
                return
            try:
                ok = self.remux_without_tracks(file_path, drop_sub_ids=[id_map[i] for i in to_remove], tag="dedup")
            except CancelException:
                raise
            except Exception as e:
                ok = False
                self.log(f"   ⚠️ Chyba mkvmerge: {e}")
            if ok:
                self.log(f"   ✨ Deduplikace dokončena: Odstraněno {len(to_remove)} duplicitních titulkových stop.")
            else:
                self.log("   ⚠️ Chyba při ukládání deduplikovaného MKV.")
        else:
            self.log("   ✅ Všechny titulkové stopy jsou unikátní.")

    def convert_ass_file_to_clean_srt(self, file_path, stream_idx, out_srt_path):
        raw_srt = out_srt_path + ".raw.srt"
        cmd = [self.ffmpeg_var.get(), '-y', '-v', 'error', '-i', file_path, '-map', f'0:{stream_idx}', '-c:s', 'srt', raw_srt]
        subprocess.run(cmd, capture_output=True, creationflags=CREATE_NO_WINDOW)
        if not os.path.exists(raw_srt):
            return False

        with open(raw_srt, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        try:
            os.remove(raw_srt)
        except Exception:
            pass

        blocks = re.split(r'\n\s*\n', content.strip())
        cleaned_blocks = []
        new_idx = 1

        for block in blocks:
            lines = [l.strip() for l in block.splitlines() if l.strip()]
            if len(lines) < 2:
                continue
            tc_line = None
            text_lines = []
            for l in lines:
                if re.match(r'^\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[,\.]\d{3}', l):
                    tc_line = l
                elif tc_line is not None:
                    if re.search(r'\{\\p[1-9]\d*\}', l):
                        continue
                    l_clean = re.sub(r'\{[^}]*\}', '', l)
                    l_clean = re.sub(r'^\s*m\s+-?\d+(\.\d+)?\s+-?\d+(\.\d+)?\s+[lbspc]\s+.*$', '', l_clean)
                    l_clean = l_clean.replace('\u200B', '').replace('\uFEFF', '').strip()
                    if l_clean:
                        text_lines.append(l_clean)
            if tc_line and text_lines:
                cleaned_blocks.append(f"{new_idx}\n{tc_line}\n" + "\n".join(text_lines))
                new_idx += 1

        if not cleaned_blocks:
            return False

        with open(out_srt_path, "w", encoding="utf-8") as f:
            f.write("\n\n".join(cleaned_blocks) + "\n")
        return True

    def convert_ass_to_srt_in_mkv(self, mkv_file, remove_fonts=True):
        self.log(f"\n📝 Kontrola a převod ASS/SSA -> SRT: {os.path.basename(mkv_file)}")
        mkv_info = self.get_mkvmerge_info(mkv_file)
        if not mkv_info:
            self.log("   ❌ Nelze načíst informace z MKV (mkvmerge -J).")
            return

        tracks_info = self.get_tracks(mkv_file)
        sub_tracks_ff = tracks_info.get('subs', [])

        ass_tracks = []
        existing_srt_fingerprints = set()

        for s in sub_tracks_ff:
            c = s.get('codec', '').lower()
            if c in ['ass', 'ssa']:
                ass_tracks.append(s)
            elif c in ['subrip', 'srt', 'text']:
                fp = self.compute_subtitle_fingerprint(mkv_file, s['idx'], c, s['lang_raw'], s.get('forced', 0))
                existing_srt_fingerprints.add(fp)

        if not ass_tracks:
            self.log("   -> Soubor neobsahuje žádné ASS/SSA titulky. Přeskakuji.")
            return

        self.log(f"   -> Nalezeno {len(ass_tracks)} ASS/SSA titulkových stop. Převádím na čisté SRT...")
        temp_dir = tempfile.mkdtemp(dir=self.temp_dir_var.get() if os.path.exists(self.temp_dir_var.get()) else None)
        target_dir = os.path.dirname(os.path.abspath(mkv_file))
        local_temp_mkv = os.path.join(target_dir, f"_ass2srt_tmp_{uuid.uuid4().hex[:6]}.mkv")

        try:
            converted_srt_map = {}
            ass_mkv_ids_to_drop = set()

            for s in ass_tracks:
                if self.cancel_flag:
                    raise CancelException()
                mkv_id = s['mkv_id']
                ass_mkv_ids_to_drop.add(mkv_id)
                out_srt = os.path.join(temp_dir, f"conv_{mkv_id}.srt")
                ok = self.convert_ass_file_to_clean_srt(mkv_file, s['idx'], out_srt)
                if not ok:
                    self.log(f"   ⚠️ Stopa ID {mkv_id} ({s['lang_raw'].upper()}) je po vyčištění ASS značek prázdná -> Bude odstraněna.")
                    continue

                fp_new = self.compute_srt_file_fingerprint(out_srt, s['lang_raw'], s.get('forced', 0))
                if fp_new in existing_srt_fingerprints:
                    self.log(f"   🛡️ Stopa ID {mkv_id} ({s['lang_raw'].upper()}) už má v souboru identický SRT ekvivalent -> ASS stopa bude odstraněna bez vzniku duplikátu.")
                    continue

                existing_srt_fingerprints.add(fp_new)
                converted_srt_map[mkv_id] = (out_srt, s)
                self.log(f"   ✅ Stopa ID {mkv_id} ({s['lang_raw'].upper()}) úspěšně převedena na čisté SRT.")

            cmd = [self.mkvmerge_var.get(), "-o", local_temp_mkv]
            if remove_fonts:
                cmd.append("--no-attachments")

            kept_sub_mkv_ids = [str(s['mkv_id']) for s in sub_tracks_ff if s['mkv_id'] not in ass_mkv_ids_to_drop]
            if kept_sub_mkv_ids:
                cmd.extend(["--subtitle-tracks", ",".join(kept_sub_mkv_ids)])
            else:
                cmd.append("--no-subtitles")

            cmd.append(mkv_file)

            input_idx_map = {}
            curr_inp = 1
            for mkv_id, (srt_path, s_info) in converted_srt_map.items():
                forced_flag = "yes" if s_info.get('forced', 0) else "no"
                cmd.extend([
                    "--language", f"0:{s_info['lang_raw']}",
                    "--forced-track", f"0:{forced_flag}",
                    "--default-track", "0:no"
                ])
                if s_info.get('title_raw'):
                    cmd.extend(["--track-name", f"0:{s_info['title_raw']}"])
                cmd.append(srt_path)
                input_idx_map[mkv_id] = curr_inp
                curr_inp += 1

            track_order = []
            for t in mkv_info.get("tracks", []):
                tid = t["id"]
                if tid in ass_mkv_ids_to_drop:
                    if tid in input_idx_map:
                        track_order.append(f"{input_idx_map[tid]}:0")
                else:
                    track_order.append(f"0:{tid}")

            if track_order:
                cmd.extend(["--track-order", ",".join(track_order)])

            self.run_cancellable(cmd)
            if os.path.exists(local_temp_mkv):
                safe_replace_file(local_temp_mkv, mkv_file)
                self.log("   🎉 HOTOVO: ASS/SSA titulky nahrazeny čistými SRT stopami!")
        finally:
            if os.path.exists(local_temp_mkv):
                try: os.remove(local_temp_mkv)
                except Exception: pass
            shutil.rmtree(temp_dir, ignore_errors=True)

    def start_ass_or_dedup_pipeline(self, do_ass=True, do_dedup=True):
        target = self.ass_target_var.get().strip()
        if not target or not os.path.exists(target):
            messagebox.showerror("Chyba", "Zvolte platný soubor nebo složku!", parent=self.root)
            return
        self.save_config()
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_ass_start.config(state="disabled")
        self.btn_dedup_only.config(state="disabled")

        def _worker():
            try:
                files = [target] if (os.path.isfile(target) and target.lower().endswith('.mkv')) else sorted([str(p) for p in Path(target).rglob("*.mkv")])
                total = len(files)
                for i, f in enumerate(files, 1):
                    if self.cancel_flag:
                        raise CancelException()
                    self.progress_var.set(((i - 1) / max(1, total)) * 100)
                    if do_ass:
                        self.convert_ass_to_srt_in_mkv(f, remove_fonts=self.ass_remove_fonts.get())
                    if do_dedup:
                        self.deduplicate_subtitles_in_mkv(f)
                self.progress_var.set(100)
                self.log("\n🏁 Zpracování ASS->SRT a deduplikace dokončeno.")
            except CancelException:
                self.log("🛑 Operace přerušena.")
            finally:
                self.root.after(0, lambda: self.btn_ass_start.config(state="normal"))
                self.root.after(0, lambda: self.btn_dedup_only.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_worker, daemon=True).start()

    # =========================================================================
    # JÁDRO SYNCHRONIZAČNÍ MATEMATIKY
    # =========================================================================
    # Model: čas v kvalitním souboru  t_g = delay + t_b / tempo
    #   t_b ... čas ve zdroji dabingu, tempo < 1 = dabing se zpomaluje (např. PAL 25 -> 23.976)
    # Měřený posun okna "o" = t_g - t_b (kladný = dabing je potřeba zpozdit).

    SR_MEASURE = 8000

    def extract_mono_pcm(self, file_path, stream_idx, start, duration, atempo=None):
        """Vytáhne úsek zvuku jako mono 8 kHz float32 (přes rouru, bez dočasných souborů). None = selhalo/prázdné."""
        if self.cancel_flag:
            raise CancelException()
        cmd = [self.ffmpeg_var.get(), "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, duration):.3f}",
               "-i", file_path, "-map", f"0:{stream_idx}"]
        if atempo and abs(1.0 - atempo) > 1e-6:
            cmd.extend(["-filter:a", f"atempo={atempo:.8f}"])
        cmd.extend(["-ac", "1", "-ar", str(self.SR_MEASURE), "-f", "s16le", "-"])
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
        except Exception:
            return None
        if proc.returncode != 0 or len(proc.stdout) < self.SR_MEASURE * 2:
            return None
        return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32)

    @staticmethod
    def stretch_by_resample(samples, tempo):
        """Natáhne signál o 1/tempo převzorkováním (mění i výšku tónu přesně tak, jak to dělá PAL zrychlení)."""
        if abs(1.0 - tempo) < 1e-9:
            return samples
        fr = Fraction(1.0 / tempo).limit_denominator(5000)
        return signal.resample_poly(samples, fr.numerator, fr.denominator).astype(np.float32)

    @classmethod
    def xcorr_offset(cls, ag, ab, envelope=False):
        """Křížová korelace. Vrací (posun_s, kvalita). Posun = o kolik později je obsah v ag než v ab.
        Kvalita = poměr hlavní špičky k nejvyšší vedlejší špičce (cca 1.0 = šum, > 1.5 = jasná shoda)."""
        if ag is None or ab is None or len(ag) < 100 or len(ab) < 100:
            return None, 0.0
        if envelope:
            step = 80
            n_g = (len(ag) // step) * step
            n_b = (len(ab) // step) * step
            env_g = np.sqrt(np.mean(ag[:n_g].reshape(-1, step) ** 2, axis=1))
            env_b = np.sqrt(np.mean(ab[:n_b].reshape(-1, step) ** 2, axis=1))
            sig_g = np.maximum(0, np.diff(env_g, prepend=env_g[0]))
            sig_b = np.maximum(0, np.diff(env_b, prepend=env_b[0]))
            rate = cls.SR_MEASURE / step
            guard = 5
        else:
            sig_g, sig_b = ag, ab
            rate = float(cls.SR_MEASURE)
            guard = int(0.05 * cls.SR_MEASURE)
        sig_g = sig_g - np.mean(sig_g)
        sig_b = sig_b - np.mean(sig_b)
        if not np.any(sig_g) or not np.any(sig_b):
            return None, 0.0
        corr = signal.correlate(sig_g, sig_b, mode='full', method='fft')
        k = int(np.argmax(corr))
        peak = float(corr[k])
        if peak <= 0:
            return None, 0.0
        masked = corr.copy()
        masked[max(0, k - guard):k + guard + 1] = -np.inf
        second = float(np.max(masked)) if np.isfinite(np.max(masked)) else 0.0
        quality = peak / second if second > 0 else 99.0
        return (k - (len(sig_b) - 1)) / rate, quality

    def measure_residual(self, t_g, tempo, delay, win, idx_g, idx_b, file_good, file_bad, envelope, method):
        """Změří, o kolik se skutečnost liší od modelu (tempo, delay) v okně začínajícím v čase t_g kvalitního souboru.
        method = 'resample' (vrací i výšku tónu, typické pro PAL) nebo 'atempo' (zachová výšku tónu)."""
        t_b = (t_g - delay) * tempo
        if t_b < 0:
            return None, 0.0
        ag = self.extract_mono_pcm(file_good, idx_g, t_g, win)
        if ag is None:
            return None, 0.0
        if method == "atempo" and abs(1.0 - tempo) > 1e-6:
            ab = self.extract_mono_pcm(file_bad, idx_b, t_b, win * tempo, atempo=tempo)
        else:
            ab = self.extract_mono_pcm(file_bad, idx_b, t_b, win * tempo)
            if ab is not None:
                ab = self.stretch_by_resample(ab, tempo)
        return self.xcorr_offset(ag, ab, envelope=envelope)

    def prescan_tempo(self, dur_g, dur_b, idx_g, idx_b, file_good, file_bad, envelope, candidates=None):
        """Předběžný test standardních převodů snímkování. Pro každý kandidát se zdroj dabingu nejdřív natáhne
        a teprve potom porovná. Původní radar porovnával nenatažené úseky, což u PAL (4 %) rozmaže shodu.
        Vrací (název, tempo, delay, metoda) nebo None."""
        win = 120.0
        probes = [0.30, 0.50, 0.70]
        tol = 0.25 if envelope else 0.15
        best = None
        for method in ("resample", "atempo"):
            for name, tempo in (candidates or STANDARD_TEMPOS):
                if abs(1.0 - tempo) < 1e-9:
                    continue
                offs, quals = [], []
                for p in probes:
                    t_g = dur_g * p
                    if (t_g * tempo + win * tempo + 5) > dur_b:
                        continue
                    o, q = self.measure_residual(t_g, tempo, 0.0, win, idx_g, idx_b, file_good, file_bad, envelope, method)
                    if o is not None:
                        offs.append(o)
                        quals.append(q)
                if len(offs) < 2:
                    continue
                med = float(np.median(offs))
                agree = [o for o in offs if abs(o - med) <= tol]
                score = (len(agree), float(np.median(quals)))
                self.log(f"   · {name} [{method}]: posuny {', '.join(f'{o:.2f}' for o in offs)} s | shoda {len(agree)}/{len(offs)} | kvalita {score[1]:.2f}")
                if len(agree) >= 2 and (best is None or score > best[0]):
                    best = (score, name, tempo, float(np.median(agree)), method)
            if best is not None:
                break
        if best is None:
            return None
        return best[1], best[2], best[3], best[4]

    def verify_sync_solution(self, tempo, delay, dur_g, dur_b, idx_g, idx_b, file_good, file_bad, envelope, n_points=8, methods=None):
        """Kontrolní měření po celé délce filmu (5–95 %). Vrací dict s výsledkem a seznamem bodů."""
        win = 40.0
        tol = 0.12 if envelope else 0.08
        if methods is None:
            methods = ["resample", "atempo"] if abs(1.0 - tempo) > 1e-6 else ["resample"]
        points = []
        for p in np.linspace(0.05, 0.95, n_points):
            t_g = dur_g * float(p)
            t_b = (t_g - delay) * tempo
            if t_g + win > dur_g or t_b < 1.0 or (t_b + win * tempo) > dur_b:
                continue
            best_r = None
            for m in methods:
                r, q = self.measure_residual(t_g, tempo, delay, win, idx_g, idx_b, file_good, file_bad, envelope, m)
                if r is not None and (best_r is None or abs(r) < abs(best_r[0])):
                    best_r = (r, q, m)
                if best_r is not None and abs(best_r[0]) <= tol:
                    break
            points.append((float(p), best_r))
        measured = [(p, r) for p, r in points if r is not None]
        ok_pts = [(p, r) for p, r in measured if abs(r[0]) <= tol]
        passed = len(measured) >= 4 and len(ok_pts) >= max(4, int(np.ceil(0.75 * len(measured))))
        return {"passed": passed, "points": points, "ok": len(ok_pts), "measured": len(measured), "tol": tol,
                "median_r": float(np.median([r[0] for _, r in ok_pts])) if ok_pts else None}

    def log_verification(self, res, label=""):
        self.log(f"   🔍 KONTROLNÍ MĚŘENÍ {label}(tolerance ±{res['tol']*1000:.0f} ms):")
        for p, r in res["points"]:
            if r is None:
                self.log(f"      {int(p*100):3d} %  ...  nelze změřit")
            else:
                mark = "✅" if abs(r[0]) <= res["tol"] else "❌"
                self.log(f"      {int(p*100):3d} %  {mark} odchylka {r[0]*1000:+7.0f} ms (kvalita {r[1]:.2f}, {r[2]})")
        self.log(f"   -> Sedí {res['ok']} z {res['measured']} měřitelných bodů -> {'OVĚŘENO' if res['passed'] else 'NEOVĚŘENO'}")

    def compute_audio_offset(self, start_g, start_b, duration, idx_g, idx_b, file_good, file_bad, mode_str="classic", pre_tempo=1.0):
        """Původní měření radaru. Při chybě/prázdném úseku vrací None (dříve 0.0, což vypadalo jako platný bod)."""
        try:
            return self._compute_audio_offset_impl(start_g, start_b, duration, idx_g, idx_b, file_good, file_bad, mode_str, pre_tempo)
        except CancelException:
            raise
        except Exception as e:
            self.log(f"   ⚠️ Měření úseku selhalo: {str(e)[:160]}")
            return None

    def _compute_audio_offset_impl(self, start_g, start_b, duration, idx_g, idx_b, file_good, file_bad, mode_str="classic", pre_tempo=1.0):
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_g = os.path.join(tmpdir, "g.wav")
            wav_b = os.path.join(tmpdir, "b.wav")

            cmd_g = [self.ffmpeg_var.get(), "-y", "-v", "error", "-ss", f"{start_g:.3f}", "-t", f"{duration:.3f}", "-i", file_good, "-map", f"0:{idx_g}", "-ac", "1", "-ar", "8000", wav_g]
            self.run_cancellable(cmd_g)

            dur_b_extract = duration / pre_tempo if abs(1.0 - pre_tempo) > 0.0005 else duration
            cmd_b = [self.ffmpeg_var.get(), "-y", "-v", "error", "-ss", f"{max(0.0, start_b):.3f}", "-t", f"{dur_b_extract:.3f}", "-i", file_bad, "-map", f"0:{idx_b}"]
            if abs(1.0 - pre_tempo) > 0.0005:
                cmd_b.extend(["-filter:a", f"atempo={pre_tempo:.6f}"])
            cmd_b.extend(["-ac", "1", "-ar", "8000", wav_b])
            self.run_cancellable(cmd_b)

            try:
                sr, ag = wavfile.read(wav_g)
                _, ab = wavfile.read(wav_b)
                if len(ag) == 0 or len(ab) == 0:
                    return None
            except Exception:
                return None

            ag_f = ag.astype(np.float32)
            ab_f = ab.astype(np.float32)

            if "Obálkový" in mode_str:
                step = 80
                n_g = (len(ag_f) // step) * step
                n_b = (len(ab_f) // step) * step
                if n_g == 0 or n_b == 0:
                    return None
                env_g = np.sqrt(np.mean(ag_f[:n_g].reshape(-1, step) ** 2, axis=1))
                env_b = np.sqrt(np.mean(ab_f[:n_b].reshape(-1, step) ** 2, axis=1))
                env_g = np.maximum(0, np.diff(env_g, prepend=env_g[0]))
                env_b = np.maximum(0, np.diff(env_b, prepend=env_b[0]))
                corr = signal.correlate(env_g - np.mean(env_g), env_b - np.mean(env_b), mode='full', method='fft')
                o = (np.argmax(corr) - (len(env_b) - 1)) / 100.0
                return safe_float(o, 0.0)
            else:
                corr = signal.correlate(ag_f, ab_f, mode='full', method='fft')
                o = (np.argmax(corr) - (len(ab_f) - 1)) / sr
                return safe_float(o, 0.0)

    def compute_optical_offset(self, start_time, duration, file_good, file_bad):
        fps_opt = 25.0
        w, h = 16, 16
        frame_bytes = w * h

        def get_scene_cut_signal(filepath):
            cmd = [
                self.ffmpeg_var.get(), "-v", "error", "-ss", f"{start_time:.3f}", "-t", f"{duration:.3f}",
                "-i", filepath, "-vf", f"scale={w}:{h},fps={fps_opt}", "-f", "rawvideo", "-pix_fmt", "gray", "-"
            ]
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
            raw = np.frombuffer(proc.stdout, dtype=np.uint8)
            n_frames = len(raw) // frame_bytes
            if n_frames < 10:
                return np.array([], dtype=np.float32)
            frames = raw[:n_frames * frame_bytes].reshape((n_frames, frame_bytes)).astype(np.float32)
            diffs = np.mean(np.abs(np.diff(frames, axis=0)), axis=1)
            diffs = np.maximum(0, diffs - np.median(diffs))
            return diffs

        sig_g = get_scene_cut_signal(file_good)
        sig_b = get_scene_cut_signal(file_bad)
        if len(sig_g) == 0 or len(sig_b) == 0:
            return None
        corr = signal.correlate(sig_g, sig_b, mode='full', method='fft')
        o = (np.argmax(corr) - (len(sig_b) - 1)) / fps_opt
        return safe_float(o, 0.0)

    def execute_radar_scan(self, num_points, dur, idx_g_ref, idx_b_ref, file_good, file_bad, mode_str, scan_pass=1):
        win_sec = min(300.0, max(45.0, round(dur * 0.16)))
        max_end_pct = max(0.55, min(0.85, (dur - win_sec - 25.0) / max(1.0, dur)))
        percentages = np.linspace(0.10, max_end_pct, num_points)

        results = []
        is_optical = "Optický" in mode_str

        for i, p in enumerate(percentages, 1):
            if self.cancel_flag:
                raise CancelException()
            time_sec = dur * p
            if is_optical:
                off = self.compute_optical_offset(time_sec, min(180.0, win_sec), file_good, file_bad)
            else:
                off = self.compute_audio_offset(time_sec, time_sec, win_sec, idx_g_ref, idx_b_ref, file_good, file_bad, mode_str=mode_str, pre_tempo=1.0)
            if off is None:
                self.log(f"   Bod [{i}/{num_points}] ({int(p*100)} %)... nelze změřit (ticho / chyba čtení) -> vynechávám")
            else:
                results.append((p, off))
                self.log(f"   Bod [{i}/{num_points}] ({int(p*100)} %)... Posun: {off:.3f} s")

            base_prog = 0 if scan_pass == 1 else 25
            max_prog = 25 if scan_pass == 1 else 45
            self.progress_var.set(base_prog + ((i / num_points) * (max_prog - base_prog)))

        times = [p * dur for p, o in results]
        offsets = [o for p, o in results]

        best_fixed = []
        for ref_o in offsets:
            matches = [(p, o) for p, o in results if abs(o - ref_o) < 0.25]
            if len(matches) > len(best_fixed):
                best_fixed = matches

        # --- Detekce rozdílného sestřihu (skok v posunu místo plynulé přímky) ---
        # Dříve se dva shluky (např. -0.8 s v první půlce a +0.7 s ve druhé) mohly proložit přímkou
        # a nástroj pak dabing chybně "natáhl", nebo menšinový shluk tiše zahodil.
        self.last_cut_suspect = None
        rest = [(p, o) for p, o in results if (p, o) not in best_fixed]
        second_fixed = []
        for _, ref_o in rest:
            matches = [(p, o) for p, o in rest if abs(o - ref_o) < 0.25]
            if len(matches) > len(second_fixed):
                second_fixed = matches
        if len(best_fixed) >= 2 and len(second_fixed) >= 2:
            m1 = float(np.median([o for _, o in best_fixed]))
            m2 = float(np.median([o for _, o in second_fixed]))
            p1 = [p for p, _ in best_fixed]
            p2 = [p for p, _ in second_fixed]
            separated = max(p1) < min(p2) or max(p2) < min(p1)
            covered = (len(best_fixed) + len(second_fixed)) >= 0.7 * max(1, len(results))
            pts = sorted(best_fixed + second_fixed)
            xs = np.array([p * dur for p, _ in pts])
            ys = np.array([o for _, o in pts])
            line_rms = float(np.sqrt(np.mean((ys - np.polyval(np.polyfit(xs, ys, 1), xs)) ** 2))) if len(pts) >= 3 else 0.0
            if abs(m1 - m2) > 0.25 and separated and covered and line_rms > 0.15:
                first, second = (best_fixed, second_fixed) if min(p1) < min(p2) else (second_fixed, best_fixed)
                split_pct = (max(p for p, _ in first) + min(p for p, _ in second)) / 2.0
                self.last_cut_suspect = {
                    "offset_before": float(np.median([o for _, o in first])),
                    "offset_after": float(np.median([o for _, o in second])),
                    "around_pct": split_pct,
                }
                self.log(f"   ⚠️ SKOK V POSUNU: {self.last_cut_suspect['offset_before']:.2f} s -> {self.last_cut_suspect['offset_after']:.2f} s "
                         f"kolem {int(split_pct*100)} % filmu (pravděpodobně rozdílný sestřih).")

        best_drift = []
        if len(results) >= 3:
            for i in range(len(results)):
                for j in range(i + 1, len(results)):
                    t1, o1 = times[i], offsets[i]
                    t2, o2 = times[j], offsets[j]
                    if abs(t2 - t1) < 1:
                        continue
                    slope = (o2 - o1) / (t2 - t1)
                    if abs(slope) > 0.065:
                        continue
                    intercept = o1 - slope * t1
                    tol = 0.8 if abs(slope) < 0.003 else 3.5
                    matches = [(p, o) for p, o in results if abs(o - (slope * (p * dur) + intercept)) < tol]
                    if len(matches) > len(best_drift):
                        best_drift = matches

        drift_amount = abs(max(offsets) - min(offsets)) if offsets else 0.0

        if self.last_cut_suspect is None and len(best_drift) >= 4 and len(best_drift) > len(best_fixed) and drift_amount > 0.25:
            self.log(f"   --- Stabilní body shody (Detekován lineární posun): {len(best_drift)} z {num_points} ---")
            return best_drift, results, win_sec
        else:
            self.log(f"   --- Stabilní body shody (Fixní posun): {len(best_fixed)} z {num_points} ---")
            return best_fixed, results, win_sec

    def analyze_and_mux_pair(self, file_good, file_bad, file_out, idx_g_ref, idx_b_ref, num_points, mode_str,
                             sel_good_aud, keep_g_chap, sel_bad_aud, keep_b_chap, all_subs, v_mkv_ids,
                             interactive=True, auto_stretch=True, auto_trim=True):
        temp_dir = tempfile.mkdtemp(dir=self.temp_dir_var.get() if os.path.exists(self.temp_dir_var.get()) else None)
        try:
            dur_g = self.get_duration(file_good)
            dur_b = self.get_duration(file_bad)
            dur = min(dur_g, dur_b)
            is_optical = "Optický" in mode_str
            use_envelope = "Obálkový" in mode_str

            self.log("\n==================================================")
            self.log(f" 🛠️ AKUSTICKÝ/OPTICKÝ RADAR BĚŽÍ ({num_points} bodů | {mode_str})...")
            self.log(f"   -> Kvalitní soubor: {os.path.basename(file_good)}")
            self.log(f"   -> Dabing soubor:   {os.path.basename(file_bad)}")
            self.log("==================================================")

            def fail(msg, title="Chyba analýzy"):
                self.log(f"❌ Chyba: {msg}")
                if interactive:
                    messagebox.showerror(title, msg, parent=self.root)
                return False

            tempo, delay_sec, verification = None, None, None
            valid_results, all_results, win_sec = [], [], 40.0

            # ---------------------------------------------------------------
            # 0. FÁZE: Test standardních převodů snímkování (PAL apod.)
            # Spouští se jen tehdy, když poměr délek souborů ukazuje na jiné FPS.
            # ---------------------------------------------------------------
            ratio = dur_b / max(1.0, dur_g)
            prescan_candidates = [(n, tp) for n, tp in STANDARD_TEMPOS if abs(1.0 - tp) > 0.005 and abs(ratio - tp) < 0.02]
            if not is_optical and prescan_candidates:
                self.log(f"   -> 🧪 0. FÁZE: Poměr délek {ratio:.4f} ukazuje na jiné snímkování. Testuji standardní převody s předem nataženým dabingem...")
                ps = self.prescan_tempo(dur_g, dur_b, idx_g_ref, idx_b_ref, file_good, file_bad, use_envelope, candidates=prescan_candidates)
                if ps:
                    ps_name, ps_tempo, ps_delay, ps_method = ps
                    self.log(f"   -> 🎯 Nalezen převod [{ps_name}] (metoda {ps_method}), předběžný posun {ps_delay:.3f} s. Ověřuji po celé délce...")
                    ver = self.verify_sync_solution(ps_tempo, ps_delay, dur_g, dur_b, idx_g_ref, idx_b_ref, file_good, file_bad, use_envelope)
                    self.log_verification(ver)
                    if ver["passed"]:
                        tempo = ps_tempo
                        delay_sec = ps_delay + (ver["median_r"] or 0.0)
                        verification = ver
                        # Body pro graf přepočtené do stejného tvaru jako body radaru (posun okna v čase filmu)
                        def as_radar_point(pp, r):
                            t_c = dur * pp + 20.0
                            return (pp, t_c * (1.0 - tempo) + tempo * (ps_delay + r[0]))
                        measured_pts = [(pp, r) for pp, r in ver["points"] if r is not None]
                        all_results = [as_radar_point(pp, r) for pp, r in measured_pts]
                        valid_results = [as_radar_point(pp, r) for pp, r in measured_pts if abs(r[0]) <= ver["tol"]]
                        self.log(f"   -> ✨ Převod potvrzen. Tempo {tempo:.6f}, posun {delay_sec:.3f} s.")
                    else:
                        self.log("   -> ⚠️ Kontrolní měření převod nepotvrdilo, pokračuji klasickým radarem.")
                else:
                    self.log("   -> Žádný standardní převod se nepotvrdil, pokračuji klasickým radarem.")

            # ---------------------------------------------------------------
            # 1. FÁZE: Původní radar (beze změny měření) + nové pojistky
            # ---------------------------------------------------------------
            if tempo is None:
                valid_results, all_results, win_sec = self.execute_radar_scan(num_points, dur, idx_g_ref, idx_b_ref, file_good, file_bad, mode_str, scan_pass=1)

                min_required = max(4, int(num_points * 0.5))
                if (len(valid_results) < min_required or self.last_cut_suspect) and num_points < 15:
                    self.log("⚠️ POZOR: Data jsou roztříštěná! Spouštím záchranný sken (15 bodů)...")
                    valid_results, all_results, win_sec = self.execute_radar_scan(15, dur, idx_g_ref, idx_b_ref, file_good, file_bad, mode_str, scan_pass=2)
                    num_points = 15

                self.last_radar_debug = {"title": os.path.basename(file_good), "all_results": all_results, "valid_results": valid_results,
                                         "tempo": 1.0, "delay_sec": 0.0, "dur": dur, "win_sec": win_sec}

                if self.last_cut_suspect:
                    cs = self.last_cut_suspect
                    return fail(f"RADAR DETEKOVAL ROZDÍLNÝ SESTŘIH u '{os.path.basename(file_good)}': posun se mění skokem "
                                f"z {cs['offset_before']:.2f} s na {cs['offset_after']:.2f} s kolem {int(cs['around_pct']*100)} % filmu. "
                                f"Jedním posunem to srovnat nejde, použijte Chirurga po částech.", "Chyba analýzy - Různé sestřihy")

                min_required = 6 if num_points >= 15 else max(4, int(num_points * 0.5))
                if len(valid_results) < min_required:
                    return fail(f"RADAR DETEKOVAL RŮZNÉ DÍLY NEBO SESTŘIHY u '{os.path.basename(file_good)}' (shoda jen {len(valid_results)}/{num_points} bodů).",
                                "Chyba analýzy - Různé sestřihy")

                valid_results.sort(key=lambda x: x[0])

                slopes = []
                for i in range(len(valid_results)):
                    for j in range(i + 1, len(valid_results)):
                        p1, o1 = valid_results[i]
                        p2, o2 = valid_results[j]
                        dt = (p2 - p1) * dur
                        if dt > 40:
                            slopes.append((o2 - o1) / dt)

                median_slope = float(np.median(slopes)) if slopes else 0.0
                raw_tempo = 1.0 - median_slope

                # Kandidáti místo jediného "nejbližšího" tempa. Sousední převody (např. 25->23.976 a 25->24)
                # se liší jen o 0.1 %, hrubý odhad je od sebe spolehlivě nerozliší. Rozhodne kontrolní měření.
                candidates = sorted([(abs(raw_tempo - tp), n, tp) for n, tp in STANDARD_TEMPOS if abs(raw_tempo - tp) < 0.008])
                if candidates:
                    candidates = [(n, tp) for _, n, tp in candidates[:3]]
                    self.log(f"   -> 🎯 KVANTOVÁNÍ TEMPA: Hrubé tempo {raw_tempo:.6f} -> kandidáti: " + ", ".join(f"[{n}]" for n, _ in candidates))
                else:
                    candidates = [("Nestandardní tempo", raw_tempo)]
                    self.log(f"   -> ⚠️ Nestandardní tempo: {raw_tempo:.6f}")

                def solve_delay(cand_tempo):
                    if abs(1.0 - cand_tempo) < 0.0005:
                        return 1.0, float(np.median([o for p, o in valid_results]))
                    coarse = []
                    for p, o in valid_results:
                        t_center = (dur * p) + (win_sec / 2.0)
                        coarse.append(t_center - ((t_center - o) / cand_tempo))
                    d = float(np.median(coarse))
                    if not is_optical:
                        refined = []
                        anchors = [valid_results[len(valid_results) // 3], valid_results[(2 * len(valid_results)) // 3]]
                        for p_anc, _ in anchors:
                            t_g_anc = dur * p_anc
                            t_b_pred = (t_g_anc - d) * cand_tempo
                            if t_b_pred > 5 and (t_b_pred + 60) < dur_b:
                                res_o = self.compute_audio_offset(t_g_anc, t_b_pred, 60, idx_g_ref, idx_b_ref, file_good, file_bad, mode_str=mode_str, pre_tempo=cand_tempo)
                                if res_o is not None and abs(res_o) < 15.0:
                                    refined.append(d + res_o)
                        if refined:
                            d = float(np.median(refined))
                    return cand_tempo, d

                best = None
                for cand_name, cand_tempo in candidates:
                    c_tempo, c_delay = solve_delay(cand_tempo)
                    self.log(f"   -> Kandidát [{cand_name}]: tempo {c_tempo:.6f}, posun {c_delay:.3f} s")
                    if is_optical:
                        best = (None, cand_name, c_tempo, c_delay, None)
                        break
                    ver = self.verify_sync_solution(c_tempo, c_delay, dur_g, dur_b, idx_g_ref, idx_b_ref, file_good, file_bad, use_envelope)
                    self.log_verification(ver, f"[{cand_name}] ")
                    score = (1 if ver["passed"] else 0, ver["ok"], -abs(ver["median_r"] or 0.0))
                    if best is None or score > best[0]:
                        best = (score, cand_name, c_tempo, c_delay, ver)
                    if ver["passed"]:
                        break  # kandidáti jsou seřazeni od nejbližšího, první ověřený vyhrává

                _, chosen_name, tempo, delay_sec, verification = best
                if verification is not None and verification["passed"] and verification["median_r"] is not None:
                    delay_sec += verification["median_r"]
                self.log(f"   -> ✅ Zvoleno [{chosen_name}]: tempo {tempo:.6f}, posun {delay_sec:.3f} s.")

            # ---------------------------------------------------------------
            # Výsledek kontrolního měření rozhoduje, zda se smí pokračovat
            # ---------------------------------------------------------------
            if verification is None:
                self.log("   ⚠️ Optický režim: výsledek nebyl ověřen zvukem. Zkontrolujte poslechem!")
            elif not verification["passed"]:
                msg = (f"Kontrolní měření NEPOTVRDILO synchronizaci (sedí {verification['ok']} z {verification['measured']} bodů). "
                       f"Výsledek by pravděpodobně nebyl synchronní.")
                self.log(f"❌ {msg}")
                if not interactive:
                    return False
                if not messagebox.askyesno("Neověřená synchronizace", msg + "\n\nChcete přesto pokračovat?", parent=self.root):
                    return False

            drift = 0.0 if abs(1.0 - tempo) < 0.0005 else abs(dur * (1.0 / tempo) - dur)
            if drift == 0.0:
                tempo = 1.0

            if abs(delay_sec) < 0.015:
                delay_sec = 0.0

            self.last_radar_debug = {
                "title": os.path.basename(file_good),
                "all_results": all_results,
                "valid_results": valid_results,
                "tempo": tempo,
                "delay_sec": delay_sec,
                "dur": dur,
                "win_sec": win_sec
            }

            self.progress_var.set(50)

            all_audios = [(0, t) for t in sel_good_aud] + [(1, t) for t in sel_bad_aud]
            default_a = all_audios[0] if all_audios else None
            default_s = all_subs[0] if all_subs else None

            final_audio_end = delay_sec + (dur_b / tempo)
            overhang = final_audio_end - dur_g
            do_trim = False
            trim_tc = ""

            if overhang > 2.0:
                h = int(dur_g // 3600)
                m = int((dur_g % 3600) // 60)
                s = dur_g % 60
                trim_tc = f"{h:02d}:{m:02d}:{s:06.3f}"

                if not interactive:
                    do_trim = auto_trim
                elif overhang > 60.0:
                    self.log(f"   -> 💡 AUTO-OŘEZ: Zvuk přesahuje o {overhang:.1f} s. Bude automaticky oříznut.")
                    do_trim = True
                else:
                    ask_msg = f"Dabing po synchronizaci přesahuje obraz o {overhang:.1f} vteřin.\nMám tento přesahující konec odříznout podle obrazu?"
                    if messagebox.askyesno("Přesah na konci", ask_msg, parent=self.root):
                        do_trim = True

            has_flac = any('flac' in t.get('codec', '').lower() for t in sel_good_aud + sel_bad_aud)
            if do_trim and has_flac:
                self.log("   -> ⚠️ FLAC OCHRANA: Detekována FLAC stopa. Automatický ořez (--split) byl zakázán.")
                do_trim = False

            os.makedirs(os.path.dirname(os.path.abspath(file_out)), exist_ok=True)
            out_dir = os.path.dirname(os.path.abspath(file_out))
            base_out, ext_out = os.path.splitext(file_out)
            unique_id = uuid.uuid4().hex[:8]
            temp_base_name = f"_sync_temp_{unique_id}"
            temp_out_mkv = os.path.join(out_dir, temp_base_name + ext_out)

            delay_ms = int(round(delay_sec * 1000))

            if drift < 0.2:
                self.log(f"✅ Aplikuji čistý posun {delay_ms} ms přes MKVMerge (Režim Default: {self.default_flag_mode.get()}).")
                self.progress_var.set(75)

                cmd = [self.mkvmerge_var.get(), "-o", temp_out_mkv]
                if do_trim:
                    cmd.extend(["--split", f"parts:-{trim_tc}"])
                if not keep_g_chap:
                    cmd.append("--no-chapters")

                if sel_good_aud:
                    cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_good_aud)])
                    for t in sel_good_aud:
                        flag = self.resolve_default_flag(True, 0, t, default_a, default_s)
                        cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                else:
                    cmd.append("--no-audio")

                g_subs_sel = [t for src, t in all_subs if src == 0]
                if g_subs_sel:
                    cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in g_subs_sel)])
                    for t in g_subs_sel:
                        flag = self.resolve_default_flag(False, 0, t, default_a, default_s)
                        cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                else:
                    cmd.append("--no-subtitles")

                cmd.extend(["--video-tracks", ",".join(str(v) for v in v_mkv_ids)])  # jen skutečné video, bez obrázkových stop
                cmd.append(file_good)

                if sel_bad_aud or any(src == 1 for src, _ in all_subs) or keep_b_chap:
                    cmd.append("--no-video")
                    if not keep_b_chap:
                        cmd.append("--no-chapters")

                    if sel_bad_aud:
                        cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_bad_aud)])
                        for t in sel_bad_aud:
                            flag = self.resolve_default_flag(True, 1, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--sync", f"{t['mkv_id']}:{delay_ms}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                            if t.get('title_raw'):
                                cmd.extend(["--track-name", f"{t['mkv_id']}:{t['title_raw']}"])
                    else:
                        cmd.append("--no-audio")

                    b_subs_sel = [t for src, t in all_subs if src == 1]
                    if b_subs_sel:
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in b_subs_sel)])
                        for t in b_subs_sel:
                            flag = self.resolve_default_flag(False, 1, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--sync", f"{t['mkv_id']}:{delay_ms}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")

                    cmd.append(file_bad)

                track_order = [f"0:{vid}" for vid in v_mkv_ids]
                for src, t in all_audios:
                    track_order.append(f"{src}:{t['mkv_id']}")
                for src, t in all_subs:
                    track_order.append(f"{src}:{t['mkv_id']}")
                if track_order:
                    cmd.extend(["--track-order", ",".join(track_order)])

                self.run_cancellable(cmd)

            else:
                self.log(f"⚠️ Detekován FPS Drift ({drift:.2f} s). Tempo: {tempo:.6f}, Posun: {delay_ms} ms.")
                if interactive:
                    if not messagebox.askyesno("Natažení zvuku", f"FPS Drift vyžaduje úpravu tempa ({tempo:.6f}).\nChcete pokračovat?", parent=self.root):
                        return False
                elif not auto_stretch:
                    self.log("⏭️ Dávka: Změna tempa není povolena, přeskakuji tento díl.")
                    return False

                temp_audio_files = []
                for i, t in enumerate(sel_bad_aud):
                    if self.cancel_flag:
                        raise CancelException()
                    out_ac3 = os.path.join(temp_dir, f"cz_fixed_{i}.ac3")
                    cmd_audio = [
                        self.ffmpeg_var.get(), "-y", "-v", "warning",
                        "-i", file_bad, "-map", f"0:{t['idx']}",
                        "-filter:a", f"aresample=async=1:first_pts=0,atempo={tempo:.6f}",
                        "-c:a", "ac3", "-b:a", "640k", out_ac3
                    ]
                    self.log(f"   -> FFmpeg: Převádím zvukovou stopu {i+1}/{len(sel_bad_aud)} (atempo={tempo:.6f})...")
                    self.run_cancellable(cmd_audio)
                    temp_audio_files.append((out_ac3, t))
                    self.progress_var.set(50 + ((i + 1) / max(1, len(sel_bad_aud))) * 30)

                cmd = [self.mkvmerge_var.get(), "-o", temp_out_mkv]
                if do_trim:
                    cmd.extend(["--split", f"parts:-{trim_tc}"])
                if not keep_g_chap:
                    cmd.append("--no-chapters")

                if sel_good_aud:
                    cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_good_aud)])
                    for t in sel_good_aud:
                        flag = self.resolve_default_flag(True, 0, t, default_a, default_s)
                        cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                else:
                    cmd.append("--no-audio")

                g_subs_sel = [t for src, t in all_subs if src == 0]
                if g_subs_sel:
                    cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in g_subs_sel)])
                    for t in g_subs_sel:
                        flag = self.resolve_default_flag(False, 0, t, default_a, default_s)
                        cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                else:
                    cmd.append("--no-subtitles")

                cmd.extend(["--video-tracks", ",".join(str(v) for v in v_mkv_ids)])  # jen skutečné video, bez obrázkových stop
                cmd.append(file_good)

                sync_scale = 1.0 / tempo
                fixed_audio_input_ids = []
                current_input_idx = 1

                for ac3_path, orig_t in temp_audio_files:
                    flag = self.resolve_default_flag(True, 1, orig_t, default_a, default_s)
                    cmd.extend(["--default-track", f"0:{flag}", "--sync", f"0:{delay_ms}", "--language", f"0:{orig_t['lang_raw']}"])
                    if orig_t.get('title_raw'):
                        cmd.extend(["--track-name", f"0:{orig_t['title_raw']}"])
                    cmd.append(ac3_path)
                    fixed_audio_input_ids.append(current_input_idx)
                    current_input_idx += 1

                b_subs_sel = [t for src, t in all_subs if src == 1]
                bad_input_idx = None
                if b_subs_sel or keep_b_chap:
                    bad_input_idx = current_input_idx
                    cmd.append("--no-video")
                    cmd.append("--no-audio")
                    if not keep_b_chap:
                        cmd.append("--no-chapters")
                    if b_subs_sel:
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in b_subs_sel)])
                        for t in b_subs_sel:
                            flag = self.resolve_default_flag(False, 1, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--sync", f"{t['mkv_id']}:{delay_ms},{sync_scale:.6f}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")
                    cmd.append(file_bad)

                track_order = [f"0:{vid}" for vid in v_mkv_ids]
                for src, t in all_audios:
                    if src == 0:
                        track_order.append(f"0:{t['mkv_id']}")
                    elif src == 1:
                        fixed_idx = fixed_audio_input_ids[sel_bad_aud.index(t)]
                        track_order.append(f"{fixed_idx}:0")
                for src, t in all_subs:
                    if src == 0:
                        track_order.append(f"0:{t['mkv_id']}")
                    elif src == 1 and bad_input_idx is not None:
                        track_order.append(f"{bad_input_idx}:{t['mkv_id']}")

                if track_order:
                    cmd.extend(["--track-order", ",".join(track_order)])

                self.log("   -> MKVMerge: Skládám finální soubor...")
                self.run_cancellable(cmd)

            actual_created_files = [f for f in os.listdir(out_dir) if f.startswith(temp_base_name) and f.endswith(".mkv")]
            if actual_created_files:
                actual_created_files.sort()
                first_file_path = os.path.join(out_dir, actual_created_files[0])
                safe_replace_file(first_file_path, file_out)
                for f in actual_created_files[1:]:
                    try:
                        os.remove(os.path.join(out_dir, f))
                    except Exception:
                        pass

            self.log(f"🎉 HOTOVO: Uloženo do {os.path.basename(file_out)}")
            self.run_postprocessing_pipeline(file_out, expected_dur=dur_g)
            self.progress_var.set(100)
            return True
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    # =========================================================================
    # SPOUŠTĚČE PRO ZÁLOŽKU 1 (1:1), ZÁLOŽKU 2 (DÁVKA) A ZÁLOŽKU 3 (CHIRURG)
    # =========================================================================
    def start_single_sync(self):
        if not self.s_file_good or not self.s_file_bad:
            messagebox.showwarning("Chyba", "Nejprve vyberte oba filmy!", parent=self.root)
            return
        file_out = filedialog.asksaveasfilename(title="Kam uložit výsledek?", defaultextension=".mkv", initialfile=os.path.basename(self.s_file_good), parent=self.root)
        if not file_out:
            return

        self.save_config()
        g_ref_label = self.cb_s_good_ref.get()
        b_ref_label = self.cb_s_bad_ref.get()
        g_track = next((t for t in self.s_t_good['audio'] if t['label'] == g_ref_label), self.s_t_good['audio'][0])
        b_track = next((t for t in self.s_t_bad['audio'] if t['label'] == b_ref_label), self.s_t_bad['audio'][0])

        sel_good_aud = sort_audio_tracks([self.s_t_good['audio'][i] for i in self.lb_s_good_aud.curselection()])
        sel_bad_aud = sort_audio_tracks([self.s_t_bad['audio'][i] for i in self.lb_s_bad_aud.curselection()])
        all_subs = sort_subs_tuple(
            [(0, self.s_t_good['subs'][i]) for i in self.lb_s_good_sub.curselection()] +
            [(1, self.s_t_bad['subs'][i]) for i in self.lb_s_bad_sub.curselection()]
        )
        num_points = int(safe_float(self.cb_s_points.get().split()[0], 10))
        mode_str = self.cb_s_mode.get()

        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_s_start.config(state="disabled")

        def _worker():
            try:
                ok = self.analyze_and_mux_pair(
                    self.s_file_good, self.s_file_bad, file_out,
                    g_track['idx'], b_track['idx'], num_points, mode_str,
                    sel_good_aud, self.var_s_chap_good.get(),
                    sel_bad_aud, self.var_s_chap_bad.get(),
                    all_subs, self.s_t_good.get('mkv_v', [0]),
                    interactive=True
                )
                if ok:
                    messagebox.showinfo("Hotovo", "Remux a post-processing úspěšně dokončeny!", parent=self.root)
            except CancelException:
                self.log("🛑 Proces byl přerušen uživatelem.")
                self.progress_var.set(0)
            except Exception as e:
                self.log(f"❌ Kritická chyba: {e}")
                messagebox.showerror("Chyba", str(e), parent=self.root)
            finally:
                self.root.after(0, lambda: self.btn_s_start.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_worker, daemon=True).start()

    def start_batch_sync(self):
        if not self.batch_good_list:
            messagebox.showwarning("Chyba", "Seznam kvalitních dílů je prázdný!", parent=self.root)
            return
        out_folder = self.batch_out_dir_var.get().strip()
        if not out_folder:
            messagebox.showwarning("Chyba", "Zvolte výstupní složku pro hotové díly!", parent=self.root)
            return

        self.save_config()
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_batch_start.config(state="disabled")

        def _batch_worker():
            try:
                os.makedirs(out_folder, exist_ok=True)
                total = len(self.batch_good_list)
                ok_count, skip_count, err_count = 0, 0, 0

                aud_langs_raw = self.batch_bad_aud_langs.get().strip().lower()
                want_all_bad_aud = (aud_langs_raw == "*" or not aud_langs_raw)
                wanted_aud_langs = [normalize_lang(x) for x in aud_langs_raw.split(",") if x.strip()]

                sub_langs_raw = self.batch_bad_sub_langs.get().strip().lower()
                want_all_bad_sub = (sub_langs_raw == "*" or not sub_langs_raw)
                wanted_sub_langs = [normalize_lang(x) for x in sub_langs_raw.split(",") if x.strip()]

                num_points = int(safe_float(self.cb_s_points.get().split()[0], 10))
                mode_str = self.cb_s_mode.get()
                use_summary_filter = bool(self.batch_track_summary_state)

                for i, g_file in enumerate(self.batch_good_list):
                    if self.cancel_flag:
                        raise CancelException()

                    if self.batch_status_map.get(i) == "✅ Hotovo":
                        skip_count += 1
                        continue

                    b_file = self.batch_bad_list[i] if i < len(self.batch_bad_list) else SKIP_SLOT_LABEL
                    if not b_file or b_file == SKIP_SLOT_LABEL or not os.path.exists(b_file):
                        self.log(f"\n⏭️ [{i+1}/{total}] Přeskakuji '{os.path.basename(g_file)}' (Prázdný slot / Duplikát).")
                        skip_count += 1
                        self._update_batch_row_status(i, "⏭️ Přeskočeno")
                        continue

                    self._update_batch_row_status(i, "⚙️ Zpracovávám...")
                    t_good = self.get_tracks(g_file)
                    t_bad = self.get_tracks(b_file)

                    if not t_good['audio'] or not t_bad['audio']:
                        self.log(f"❌ [{i+1}/{total}] Chybí zvukové stopy, přeskakuji.")
                        err_count += 1
                        self._update_batch_row_status(i, "❌ Chybí zvuk")
                        continue

                    gi, bi = auto_pick_reference_pair(t_good['audio'], t_bad['audio'])
                    idx_g_ref = t_good['audio'][gi]['idx']
                    idx_b_ref = t_bad['audio'][bi]['idx']

                    if use_summary_filter:
                        sel_good_aud = sort_audio_tracks([
                            a for a in t_good['audio']
                            if self.batch_track_summary_state.get(make_track_signature("KVALITNÍ", "audio", a), self.batch_keep_g_aud.get())
                        ])
                        sel_bad_aud = sort_audio_tracks([
                            a for a in t_bad['audio']
                            if self.batch_track_summary_state.get(make_track_signature("DABING", "audio", a), (a['lang_raw'] in wanted_aud_langs or want_all_bad_aud))
                        ])
                        g_subs = [
                            (0, s) for s in t_good['subs']
                            if self.batch_track_summary_state.get(make_track_signature("KVALITNÍ", "subs", s), self.batch_keep_g_sub.get())
                        ]
                        b_subs = [
                            (1, s) for s in t_bad['subs']
                            if self.batch_track_summary_state.get(make_track_signature("DABING", "subs", s), (s['lang_raw'] in wanted_sub_langs or want_all_bad_sub))
                        ]
                    else:
                        sel_good_aud = sort_audio_tracks([a for a in t_good['audio'] if not a.get('is_ad', 0)]) if self.batch_keep_g_aud.get() else []
                        sel_bad_aud = sort_audio_tracks(list(t_bad['audio'])) if want_all_bad_aud else sort_audio_tracks([t for t in t_bad['audio'] if t['lang_raw'] in wanted_aud_langs and not t.get('is_ad', 0)])
                        g_subs = [(0, t) for t in t_good['subs']] if self.batch_keep_g_sub.get() else []
                        b_subs = [(1, t) for t in t_bad['subs']] if want_all_bad_sub else [(1, t) for t in t_bad['subs'] if t['lang_raw'] in wanted_sub_langs]

                    all_subs = sort_subs_tuple(g_subs + b_subs)
                    out_file = os.path.join(out_folder, os.path.basename(g_file))

                    try:
                        success = self.analyze_and_mux_pair(
                            g_file, b_file, out_file,
                            idx_g_ref, idx_b_ref, num_points, mode_str,
                            sel_good_aud, self.batch_keep_g_chap.get(),
                            sel_bad_aud, False,
                            all_subs, t_good.get('mkv_v', [0]),
                            interactive=False,
                            auto_stretch=self.batch_auto_stretch.get(),
                            auto_trim=self.batch_auto_trim.get()
                        )
                        if success:
                            ok_count += 1
                            self._update_batch_row_status(i, "✅ Hotovo")
                        else:
                            err_count += 1
                            self._update_batch_row_status(i, "❌ Selhalo (Sestřih)")
                    except CancelException:
                        raise
                    except Exception as ep_err:
                        self.log(f"❌ Chyba u dílu {os.path.basename(g_file)}: {ep_err}")
                        err_count += 1
                        self._update_batch_row_status(i, "❌ Chyba")

                summary = f"Dávka dokončena!\n\n✅ Úspěšně: {ok_count}\n⏭️ Přeskočeno: {skip_count}\n❌ Chyby: {err_count}"
                self.log("\n" + "=" * 50 + f"\n🏁 {summary.replace(chr(10), ' | ')}\n" + "=" * 50)
                messagebox.showinfo("Dávka dokončena", summary, parent=self.root)
            except CancelException:
                self.log("🛑 Dávkové zpracování bylo přerušeno uživatelem.")
            finally:
                self.root.after(0, lambda: self.btn_batch_start.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_batch_worker, daemon=True).start()

    def _update_batch_row_status(self, row_idx, status_text):
        self.batch_status_map[row_idx] = status_text
        def _upd():
            children = self.batch_tree.get_children()
            if row_idx < len(children):
                item = children[row_idx]
                vals = list(self.batch_tree.item(item, "values"))
                vals[3] = status_text
                self.batch_tree.item(item, values=vals)
                self.batch_tree.see(item)
        self.root.after(0, _upd)

    def run_optical_helper_for_manual(self):
        if not self.m_file_good or not self.m_file_bad:
            messagebox.showwarning("Chyba", "Nejprve v Chirurgovi vyberte oba filmy!", parent=self.root)
            return
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")

        def _opt_worker():
            try:
                dur = min(self.get_duration(self.m_file_good), self.get_duration(self.m_file_bad))
                fps_src = safe_float(self.ent_m_fps_src.get(), 25.0)
                fps_tgt = safe_float(self.ent_m_fps_tgt.get(), 23.976)
                tempo = fps_tgt / fps_src

                self.log("\n👁️ Spouštím Optický radar střihů obrazu (3 vzorky po 180 s)...")
                delays = []
                for idx_p, p in enumerate([0.20, 0.50, 0.80], 1):
                    t_g = dur * p
                    off = self.compute_optical_offset(t_g, 180, self.m_file_good, self.m_file_bad)
                    if off is None:
                        self.log(f"   Optický bod [{idx_p}/3] ({int(p*100)} %)... nelze změřit, vynechávám")
                        continue
                    t_center = t_g + 90.0
                    d_sec = t_center - ((t_center - off) / tempo)
                    delays.append(d_sec)
                    self.log(f"   Optický bod [{idx_p}/3] ({int(p*100)} %)... Odvozený počáteční posun: {d_sec*1000:.0f} ms")
                if not delays:
                    self.log("❌ Optický radar nenašel žádný měřitelný bod.")
                    return
                med_ms = int(round(float(np.median(delays)) * 1000))
                self.root.after(0, lambda: self._set_manual_delay(med_ms))
                self.log(f"✅ Optický radar doporučuje počáteční posun: {med_ms} ms.")
            except Exception as e:
                self.log(f"❌ Chyba optického radaru: {e}")
            finally:
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_opt_worker, daemon=True).start()

    def _set_manual_delay(self, val_ms):
        self.ent_m_delay.delete(0, tk.END)
        self.ent_m_delay.insert(0, str(val_ms))

    def start_manual_sync(self):
        if not self.m_file_good or not self.m_file_bad:
            messagebox.showwarning("Chyba", "Nejprve vyberte oba filmy!", parent=self.root)
            return
        file_out = filedialog.asksaveasfilename(title="Kam uložit výsledek?", defaultextension=".mkv", initialfile=os.path.basename(self.m_file_good), parent=self.root)
        if not file_out:
            return

        self.save_config()
        delay_ms = int(safe_float(self.ent_m_delay.get(), 0))
        fps_src = safe_float(self.ent_m_fps_src.get(), 25.0)
        fps_tgt = safe_float(self.ent_m_fps_tgt.get(), 23.976)

        sel_good_aud = [self.m_t_good['audio'][i] for i in self.lb_m_good_aud.curselection()]
        sel_bad_aud = [self.m_t_bad['audio'][i] for i in self.lb_m_bad_aud.curselection()]
        all_subs = sort_subs_tuple(
            [(0, self.m_t_good['subs'][i]) for i in self.lb_m_good_sub.curselection()] +
            [(1, self.m_t_bad['subs'][i]) for i in self.lb_m_bad_sub.curselection()]
        )

        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_m_start.config(state="disabled")

        def _man_worker():
            temp_dir = tempfile.mkdtemp()
            try:
                dur_g = self.get_duration(self.m_file_good)
                v_mkv_ids = self.m_t_good.get('mkv_v', [0])
                tempo = fps_tgt / fps_src

                h = int(dur_g // 3600)
                m = int((dur_g % 3600) // 60)
                s = dur_g % 60
                split_tc = f"{h:02d}:{m:02d}:{s:06.3f}"

                has_flac = any('flac' in t.get('codec', '').lower() for t in sel_good_aud + sel_bad_aud)
                do_trim = not has_flac

                all_audios = [(0, t) for t in sel_good_aud] + [(1, t) for t in sel_bad_aud]
                default_a = all_audios[0] if all_audios else None
                default_s = all_subs[0] if all_subs else None

                out_dir = os.path.dirname(os.path.abspath(file_out))
                base_out, ext_out = os.path.splitext(file_out)
                unique_id = uuid.uuid4().hex[:8]
                temp_out_mkv = os.path.join(out_dir, f"_sync_temp_{unique_id}{ext_out}")

                if abs(1.0 - tempo) < 0.0005:
                    self.log(f"🛠️ Chirurg: Aplikuji čistý posun {delay_ms} ms bez změny FPS...")
                    cmd = [self.mkvmerge_var.get(), "-o", temp_out_mkv]
                    if do_trim:
                        cmd.extend(["--split", f"parts:-{split_tc}"])
                    if not self.var_m_chap_good.get():
                        cmd.append("--no-chapters")
                    if sel_good_aud:
                        cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_good_aud)])
                        for t in sel_good_aud:
                            flag = self.resolve_default_flag(True, 0, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-audio")

                    g_subs_sel = [t for src, t in all_subs if src == 0]
                    if g_subs_sel:
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in g_subs_sel)])
                        for t in g_subs_sel:
                            flag = self.resolve_default_flag(False, 0, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")
                    cmd.extend(["--video-tracks", ",".join(str(v) for v in v_mkv_ids)])  # jen skutečné video, bez obrázkových stop
                    cmd.append(self.m_file_good)

                    cmd.append("--no-video")
                    if not self.var_m_chap_bad.get():
                        cmd.append("--no-chapters")
                    if sel_bad_aud:
                        cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_bad_aud)])
                        for t in sel_bad_aud:
                            flag = self.resolve_default_flag(True, 1, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--sync", f"{t['mkv_id']}:{delay_ms}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                            if t.get('title_raw'):
                                cmd.extend(["--track-name", f"{t['mkv_id']}:{t['title_raw']}"])
                    else:
                        cmd.append("--no-audio")

                    b_subs_sel = [t for src, t in all_subs if src == 1]
                    if b_subs_sel:
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in b_subs_sel)])
                        for t in b_subs_sel:
                            flag = self.resolve_default_flag(False, 1, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--sync", f"{t['mkv_id']}:{delay_ms}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")
                    cmd.append(self.m_file_bad)
                    self.run_cancellable(cmd)
                else:
                    self.log(f"🛠️ Chirurg: Natahuji zvuk pro FPS {fps_src} -> {fps_tgt} (tempo={tempo:.6f}) a posun {delay_ms} ms...")
                    temp_audio_files = []
                    for i, t in enumerate(sel_bad_aud):
                        out_ac3 = os.path.join(temp_dir, f"cz_fixed_{i}.ac3")
                        cmd_audio = [
                            self.ffmpeg_var.get(), "-y", "-v", "warning",
                            "-i", self.m_file_bad, "-map", f"0:{t['idx']}",
                            "-filter:a", f"aresample=async=1:first_pts=0,atempo={tempo:.6f}",
                            "-c:a", "ac3", "-b:a", "640k", out_ac3
                        ]
                        self.run_cancellable(cmd_audio)
                        temp_audio_files.append((out_ac3, t))

                    cmd = [self.mkvmerge_var.get(), "-o", temp_out_mkv]
                    if do_trim:
                        cmd.extend(["--split", f"parts:-{split_tc}"])
                    if not self.var_m_chap_good.get():
                        cmd.append("--no-chapters")
                    if sel_good_aud:
                        cmd.extend(["--audio-tracks", ",".join(str(t['mkv_id']) for t in sel_good_aud)])
                        for t in sel_good_aud:
                            flag = self.resolve_default_flag(True, 0, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-audio")

                    g_subs_sel = [t for src, t in all_subs if src == 0]
                    if g_subs_sel:
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in g_subs_sel)])
                        for t in g_subs_sel:
                            flag = self.resolve_default_flag(False, 0, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")
                    cmd.extend(["--video-tracks", ",".join(str(v) for v in v_mkv_ids)])  # jen skutečné video, bez obrázkových stop
                    cmd.append(self.m_file_good)

                    fixed_audio_input_ids = []
                    current_input_idx = 1
                    for ac3_path, orig_t in temp_audio_files:
                        flag = self.resolve_default_flag(True, 1, orig_t, default_a, default_s)
                        cmd.extend(["--default-track", f"0:{flag}", "--sync", f"0:{delay_ms}", "--language", f"0:{orig_t['lang_raw']}"])
                        if orig_t.get('title_raw'):
                            cmd.extend(["--track-name", f"0:{orig_t['title_raw']}"])
                        cmd.append(ac3_path)
                        fixed_audio_input_ids.append(current_input_idx)
                        current_input_idx += 1

                    bad_input_idx = current_input_idx
                    cmd.append("--no-video")
                    cmd.append("--no-audio")
                    if not self.var_m_chap_bad.get():
                        cmd.append("--no-chapters")

                    b_subs_sel = [t for src, t in all_subs if src == 1]
                    if b_subs_sel:
                        sync_scale = 1.0 / tempo
                        cmd.extend(["--subtitle-tracks", ",".join(str(t['mkv_id']) for t in b_subs_sel)])
                        for t in b_subs_sel:
                            flag = self.resolve_default_flag(False, 1, t, default_a, default_s)
                            cmd.extend(["--default-track", f"{t['mkv_id']}:{flag}", "--sync", f"{t['mkv_id']}:{delay_ms},{sync_scale:.6f}", "--language", f"{t['mkv_id']}:{t['lang_raw']}"])
                    else:
                        cmd.append("--no-subtitles")
                    cmd.append(self.m_file_bad)

                    track_order = [f"0:{vid}" for vid in v_mkv_ids]
                    for t in sel_good_aud:
                        track_order.append(f"0:{t['mkv_id']}")
                    for idx_a, _ in enumerate(sel_bad_aud):
                        track_order.append(f"{fixed_audio_input_ids[idx_a]}:0")
                    for src, t in all_subs:
                        if src == 0:
                            track_order.append(f"0:{t['mkv_id']}")
                        else:
                            track_order.append(f"{bad_input_idx}:{t['mkv_id']}")
                    if track_order:
                        cmd.extend(["--track-order", ",".join(track_order)])
                    self.run_cancellable(cmd)

                actual_created_files = [f for f in os.listdir(out_dir) if f.startswith(f"_sync_temp_{unique_id}") and f.endswith(".mkv")]
                if actual_created_files:
                    actual_created_files.sort()
                    first_file_path = os.path.join(out_dir, actual_created_files[0])
                    safe_replace_file(first_file_path, file_out)
                    for f in actual_created_files[1:]:
                        try:
                            os.remove(os.path.join(out_dir, f))
                        except Exception:
                            pass

                self.log("🎉 Manuální Chirurg dokončil remux!")
                self.run_postprocessing_pipeline(file_out, expected_dur=dur_g)
                self.progress_var.set(100)
                messagebox.showinfo("Hotovo", "Manuální operace a post-processing úspěšně dokončeny!", parent=self.root)
            except CancelException:
                self.log("🛑 Chirurg přerušen.")
            except Exception as e:
                self.log(f"❌ Chyba Chirurga: {e}")
                messagebox.showerror("Chyba", str(e), parent=self.root)
            finally:
                shutil.rmtree(temp_dir, ignore_errors=True)
                self.root.after(0, lambda: self.btn_m_start.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_man_worker, daemon=True).start()

    # =========================================================================
    # LOGIKA ZÁLOŽKY 4: AUTO FORCED PGS MUXER
    # =========================================================================
    def forced_process_single(self):
        file = filedialog.askopenfilename(filetypes=[("MKV Video", "*.mkv")])
        if file:
            threading.Thread(target=self.run_forced_pipeline, args=([file],), daemon=True).start()

    def forced_process_folder(self):
        folder = filedialog.askdirectory()
        if folder:
            files = sorted([str(p) for p in Path(folder).rglob("*.mkv")])
            if not files:
                messagebox.showinfo("Info", "Ve vybrané složce nejsou žádné MKV soubory.")
                return
            threading.Thread(target=self.run_forced_pipeline, args=(files,), daemon=True).start()

    def process_forced_pgs_on_single_file(self, mkv_file):
        temp_dir = self.temp_dir_var.get()
        os.makedirs(temp_dir, exist_ok=True)
        mkvmerge = self.mkvmerge_var.get()
        mkvextract = self.mkvextract_var.get()
        if not mkvextract or not os.path.exists(mkvextract):
            cand = os.path.join(os.path.dirname(mkvmerge), "mkvextract.exe")
            if os.path.exists(cand):
                mkvextract = cand
                self.mkvextract_var.set(cand)

        bdsup2sub = self.bdsup2sub_var.get()

        if not os.path.exists(mkvmerge) or not os.path.exists(mkvextract):
            self.log(f"  ❌ CHYBA Forced PGS: MKVMerge nebo MKVExtract nenalezen ({mkvextract})!")
            return
        if not os.path.exists(bdsup2sub):
            self.log(f"  ❌ CHYBA Forced PGS: BDSup2Sub.jar nenalezen na cestě '{bdsup2sub}'!")
            return

        movie_name = Path(mkv_file).stem
        self.log(f"\n🔎 Auto Forced PGS kontrola: {movie_name}")

        mkv_info = self.get_mkvmerge_info(mkv_file)
        if not mkv_info:
            self.log("  ❌ Nelze načíst info z MKV přes mkvmerge -J.")
            return

        already_processed = False
        cz_pgs_track_ids = []

        for track in mkv_info.get("tracks", []):
            if track.get("type") == "subtitles":
                props = track.get("properties", {})
                lang_raw = props.get("language", "") or props.get("language_ietf", "")
                lang = normalize_lang(lang_raw)
                codec = (props.get("codec_id", "") + " " + track.get("codec", "")).upper()
                name = props.get("track_name", "")
                is_forced = props.get("forced_track", False) or bool(re.search(r"(?i)forced", name))

                if "PGS" in codec and lang == "cze":
                    if is_forced:
                        already_processed = True
                        break
                    else:
                        cz_pgs_track_ids.append(track["id"])

        if already_processed:
            self.log("  -> 🛡️ Film už obsahuje CZ PGS Forced stopu (kontrola duplicity). Přeskakuji.")
            return

        if not cz_pgs_track_ids:
            self.log("  -> Film neobsahuje žádnou vhodnou CZ PGS stopu k extrakci. Přeskakuji.")
            return

        temp_sup = os.path.join(temp_dir, "temp.sup")
        temp_forced_sup = os.path.join(temp_dir, "temp_forced.sup")
        forced_found = False
        forced_count = 0

        self.log(f"  -> Nalezeno {len(cz_pgs_track_ids)} CZ PGS stop {cz_pgs_track_ids}. Zahajuji analýzu...")

        for track_id in cz_pgs_track_ids:
            if self.cancel_flag:
                raise CancelException()
            self.log(f"  -> Zkouším extrahovat a filtrovat stopu ID {track_id}...")
            if os.path.exists(temp_sup): os.remove(temp_sup)
            if os.path.exists(temp_forced_sup): os.remove(temp_forced_sup)

            subprocess.run([mkvextract, "tracks", mkv_file, f"{track_id}:{temp_sup}"], capture_output=True, creationflags=CREATE_NO_WINDOW)
            if not os.path.exists(temp_sup):
                self.log(f"  ❌ Extrakce stopy {track_id} selhala.")
                continue

            cmd_bds = ["java", "-jar", bdsup2sub, temp_sup, "-o", temp_forced_sup, "--forced-only"]
            proc_bds = subprocess.run(cmd_bds, capture_output=True, text=True, errors="ignore", creationflags=CREATE_NO_WINDOW)
            combined_out = (proc_bds.stdout or "") + "\n" + (proc_bds.stderr or "")

            match = re.search(r"Detected (\d+) forced captions", combined_out)
            if match:
                count = int(match.group(1))
                if count > 0 and os.path.exists(temp_forced_sup):
                    forced_count = count
                    forced_found = True
                    self.log(f"  -> ✨ ÚSPĚCH: Nalezeno {forced_count} forced titulků ve stopě {track_id}!")
                    break

            self.log(f"  -> Stopa ID {track_id} neobsahuje forced záznamy. Uklízím a zkouším další...")
            if os.path.exists(temp_sup): os.remove(temp_sup)
            if os.path.exists(temp_forced_sup): os.remove(temp_forced_sup)

        if not forced_found:
            self.log("  -> Žádná z dostupných CZ PGS stop neobsahuje forced titulky. Přeskakuji.")
            return

        self.log("  -> Připravuji MUX nové CZ Forced PGS stopy...")
        target_dir = os.path.dirname(os.path.abspath(mkv_file))
        local_temp_mkv = os.path.join(target_dir, f"_forced_tmp_{uuid.uuid4().hex[:6]}.mkv")
        merge_args = [mkvmerge, "-o", local_temp_mkv]
        pgs_cz_n, pgs_cz_f, pgs_en = [], [], []
        srt_cz_n, srt_cz_f, srt_en = [], [], []
        other_subs, videos, audios = [], [], []

        for track in mkv_info.get("tracks", []):
            t_id = track["id"]
            t_type = track["type"]
            props = track.get("properties", {})
            codec = (props.get("codec_id", "") + " " + track.get("codec", "")).upper()
            lang = normalize_lang(props.get("language", "") or props.get("language_ietf", ""))
            name = props.get("track_name", "")

            if t_type == "video": videos.append(f"0:{t_id}")
            if t_type == "audio":
                audios.append(f"0:{t_id}")
                if "Vypnout" in self.default_flag_mode.get():
                    merge_args.extend(["--default-track", f"{t_id}:no"])
            if t_type == "subtitles":
                is_forced = props.get("forced_track", False) or bool(re.search(r"(?i)forced", name))
                is_sdh = props.get("hearing_impaired_track", False) or bool(re.search(r"(?i)sdh", name))
                merge_args.extend(["--default-track", f"{t_id}:no"])
                if is_forced: merge_args.extend(["--forced-track", f"{t_id}:yes"])
                if is_sdh: merge_args.extend(["--hearing-impaired-flag", f"{t_id}:yes"])

                if name:
                    red_words = ["forced", "sdh", "czech", "cesky", "česky", "čeština", "cz", "english", "eng", "en"]
                    new_name = name
                    for word in red_words:
                        new_name = re.sub(rf"(?i)\b{word}\b", "", new_name)
                    new_name = re.sub(r"\(\s*\)|\[\s*\]", "", new_name).strip(" -_.,:;")
                    new_name = re.sub(r"\s+", " ", new_name).strip()
                    merge_args.extend(["--track-name", f"{t_id}:{new_name}"])

                t_ref = f"0:{t_id}"
                if "PGS" in codec:
                    if lang == "cze":
                        pgs_cz_f.append(t_ref) if is_forced else pgs_cz_n.append(t_ref)
                    elif lang == "eng": pgs_en.append(t_ref)
                    else: other_subs.append(t_ref)
                elif any(c in codec for c in ["TEXT", "SRT", "UTF8", "ASCII", "SUBRIP"]):
                    if lang == "cze":
                        srt_cz_f.append(t_ref) if is_forced else srt_cz_n.append(t_ref)
                    elif lang == "eng": srt_en.append(t_ref)
                    else: other_subs.append(t_ref)
                else:
                    other_subs.append(t_ref)

        merge_args.append(mkv_file)
        merge_args.extend(["--language", "0:cze", "--default-track", "0:no", "--forced-track", "0:yes", "--track-name", "0:", temp_forced_sup])
        track_order = videos + audios + pgs_cz_n + ["1:0"] + pgs_cz_f + pgs_en + srt_cz_n + srt_cz_f + srt_en + other_subs
        merge_args.extend(["--track-order", ",".join(track_order)])

        self.log("  -> Muxuji nový MKV...")
        proc_mux = subprocess.run(merge_args, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
        if proc_mux.returncode in (0, 1) and os.path.exists(local_temp_mkv):
            safe_replace_file(local_temp_mkv, mkv_file)
            self.log("  ✅ HOTOVO: Forced PGS stopa úspěšně vložena a původní soubor aktualizován!")
        else:
            self.log(f"  ❌ Chyba muxování MKVMerge: {(proc_mux.stderr or proc_mux.stdout)[-300:]}")

        for p_tmp in (temp_sup, temp_forced_sup, local_temp_mkv):
            if os.path.exists(p_tmp):
                try: os.remove(p_tmp)
                except Exception: pass

    def run_forced_pipeline(self, files):
        self.save_config()
        self.cancel_flag = False
        self.root.after(0, lambda: self.btn_global_cancel.config(state="normal"))
        total = len(files)
        self.log(f"\n=== SPUŠTĚN AUTO FORCED PGS MUXER ({total} souborů) ===")

        try:
            for idx, mkv_file in enumerate(files, 1):
                if self.cancel_flag:
                    raise CancelException()
                self.progress_var.set((idx - 1) / max(1, total) * 100)
                self.process_forced_pgs_on_single_file(mkv_file)
            self.progress_var.set(100)
            self.log("\n=== AUTO FORCED PGS MUXER DOKONČEN ===")
        except CancelException:
            self.log("🛑 Forced PGS Muxer přerušen.")
        finally:
            self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

    # =========================================================================
    # LOGIKA ZÁLOŽKY 7: ČISTIČ PRÁZDNÝCH TITULKŮ
    # =========================================================================
    def is_text_sub_empty(self, file_path, stream_index):
        cmd = [self.ffmpeg_var.get(), '-v', 'quiet', '-i', file_path, '-map', f'0:{stream_index}', '-f', 'srt', '-']
        result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line or re.match(r'^\d+$', line) or re.match(r'^\d{2}:\d{2}:\d{2},\d{3}.*-->', line):
                continue
            line = re.sub(r'<[^>]+>', '', line)
            line = re.sub(r'{\\[^}]+}', '', line)
            line = line.replace('\u200B', '').replace('\uFEFF', '').strip()
            if line:
                return False
        return True

    def is_bitmap_sub_empty(self, file_path, stream_index):
        cmd = [self.ffmpeg_var.get(), '-v', 'warning', '-i', file_path, '-map', f'0:{stream_index}', '-c', 'copy', '-f', 'null', '-']
        result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
        match = re.search(r'frame=\s*(\d+)', result.stderr)
        if match and int(match.group(1)) == 0:
            return True
        if "size=       0kB" in result.stderr or "size=       0KiB" in result.stderr:
            return True
        return False

    def clean_single_mkv_subtitles(self, file_path):
        self.log(f"\n🧹 Čistič titulků analyzuje: {os.path.basename(file_path)}")
        cmd = [self.ffprobe_var.get(), '-v', 'quiet', '-print_format', 'json', '-show_streams', '-select_streams', 's', file_path]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', creationflags=CREATE_NO_WINDOW)
        streams = json.loads(res.stdout).get('streams', []) if res.returncode == 0 else []
        if not streams:
            self.log("   ╰─ Žádné titulkové stopy.")
            return

        to_remove = []
        for s in streams:
            if self.cancel_flag:
                raise CancelException()
            idx = s['index']
            codec = s.get('codec_name', '')
            if codec in ['srt', 'ass', 'ssa', 'subrip', 'text']:
                is_empty = self.is_text_sub_empty(file_path, idx)
            elif codec in ['hdmv_pgs_subtitle', 'dvd_subtitle']:
                is_empty = self.is_bitmap_sub_empty(file_path, idx)
            else:
                is_empty = False

            if is_empty:
                self.log(f"   ❌ [SMAZAT] Stopa {idx} ({codec}) je prázdná.")
                to_remove.append(idx)
            else:
                self.log(f"   ✅ [Ponechat] Stopa {idx} ({codec}) obsahuje data.")

        if to_remove:
            # Remux přes mkvmerge (dříve FFmpeg, který z obrázkových příloh vyráběl video stopy V_MJPEG)
            id_map = self.ffprobe_sub_index_to_mkv_id(file_path)
            if id_map is None or any(i not in id_map for i in to_remove):
                self.log("   ⚠️ Nelze spárovat titulkové stopy ffprobe a mkvmerge, čištění přeskakuji (soubor beze změny).")
                return
            try:
                ok = self.remux_without_tracks(file_path, drop_sub_ids=[id_map[i] for i in to_remove], tag="clean")
            except CancelException:
                raise
            except Exception as e:
                ok = False
                self.log(f"   ⚠️ Chyba mkvmerge: {e}")
            if ok:
                self.log(f"   ✨ Odstraněno {len(to_remove)} prázdných stop a uloženo.")
            else:
                self.log("   ⚠️ Chyba při remuxu čističe.")

    def start_cleaner_pipeline(self):
        target = self.cleaner_target_var.get().strip()
        if not target or not os.path.exists(target):
            messagebox.showerror("Chyba", "Zvolte platný soubor nebo složku!", parent=self.root)
            return
        self.cancel_flag = False
        self.btn_global_cancel.config(state="normal")
        self.btn_cleaner_start.config(state="disabled")

        def _clean_worker():
            try:
                if os.path.isfile(target) and target.lower().endswith('.mkv'):
                    self.clean_single_mkv_subtitles(target)
                elif os.path.isdir(target):
                    files = sorted([str(p) for p in Path(target).rglob("*.mkv")])
                    for i, f in enumerate(files, 1):
                        if self.cancel_flag:
                            raise CancelException()
                        self.progress_var.set((i / max(1, len(files))) * 100)
                        self.clean_single_mkv_subtitles(f)
                self.progress_var.set(100)
                self.log("🏁 Čištění titulků dokončeno.")
            except CancelException:
                self.log("🛑 Čištění přerušeno.")
            finally:
                self.root.after(0, lambda: self.btn_cleaner_start.config(state="normal"))
                self.root.after(0, lambda: self.btn_global_cancel.config(state="disabled"))

        threading.Thread(target=_clean_worker, daemon=True).start()


if __name__ == "__main__":
    root = tk.Tk()
    app = TrackForgeApp(root)
    root.mainloop()