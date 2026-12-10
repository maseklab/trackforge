"""Texts for the codes the core returns (Czech and English).

The core itself works with codes and numbers. These texts serve the desktop app (Czech, word for word as since
0.1.0-dev.1) and the command line (--lang cs | en). Applications may also use their own translations of the codes.
"""

ROLE_TEXT = {
    "cs": {
        "main": "hlavní stopa",
        "same": "stejný mix",
        "commentary": "komentář",
        "ad": "popis pro nevidomé",
        "score": "jen hudba",
        "other": "jiný dabing / mix",
        "unknown": "nelze určit",
    },
    "en": {
        "main": "main track",
        "same": "same mix",
        "commentary": "commentary",
        "ad": "audio description",
        "score": "music only",
        "other": "different dub / mix",
        "unknown": "cannot tell",
    },
}

CONFIDENCE_TEXT = {
    "cs": {"certain": "jistá", "high": "vysoká", "medium": "střední", "by_label": "podle názvu", "none": "-"},
    "en": {"certain": "certain", "high": "high", "medium": "medium", "by_label": "by label", "none": "-"},
}

# Audio verdict of one track compared with the main track of its language
_AUDIO_WHY = {
    "cs": {
        "main_of_language": "hlavní stopa jazyka",
        "audio_same": "zní stejně jako hlavní stopa (jiný formát, kopie, fallback); {m}",
        "audio_ad": "stejný film + řeč navíc v pauzách; {m}",
        "audio_commentary": "film je potlačený a přes něj mluví někdo jiný; {m}",
        "audio_other": "jiný zvuk se stejnou stavbou (jiný dabing nebo jiný mix); {m}",
        "audio_failed": "zvuk se nepodařilo změřit",
        "": "",
    },
    "en": {
        "main_of_language": "main track of the language",
        "audio_same": "sounds the same as the main track (other format, copy, fallback); {m}",
        "audio_ad": "same film + extra speech in the pauses; {m}",
        "audio_commentary": "the film is turned down and somebody else talks over it; {m}",
        "audio_other": "different sound with the same structure (another dub or mix); {m}",
        "audio_failed": "the sound could not be measured",
        "": "",
    },
}

_METRICS = {
    "cs": "shoda s hlavní stopou {match:.0f} %, řeč navíc {extra:.0f} %",
    "en": "match with the main track {match:.0f} %, extra speech {extra:.0f} %",
}

_FINAL = {
    "cs": {
        "label_confirmed": "{label} a zvuk to potvrzuje; {why}",
        "label_but_sounds_like": "{label}, ale zní spíš jako {audio}; {why}",
        "label_but_same": "{label}, ale zní stejně jako hlavní stopa – nejspíš chybný název; {why}",
        "label_unclear": "{label}; zvuk to jasně nepotvrdil (možná tichý komentář nebo jiný mix); {why}",
        "label_unverified": "{label}; zvukem neověřeno ({why_or_nothing})",
        "unlabeled_by_audio": "NEOZNAČENO, podle zvuku {audio}; {why}",
        "audio": "{why}",
        "only_track_of_language": "jediná stopa jazyka",
        "not_measured": "neměřeno",
        "_label": "označeno jako {role}",
        "_nothing": "není s čím porovnat",
    },
    "en": {
        "label_confirmed": "{label} and the sound confirms it; {why}",
        "label_but_sounds_like": "{label}, but it sounds more like {audio}; {why}",
        "label_but_same": "{label}, but it sounds the same as the main track – probably a wrong name; {why}",
        "label_unclear": "{label}; the sound did not confirm it clearly (maybe a quiet commentary or another mix); {why}",
        "label_unverified": "{label}; not verified by sound ({why_or_nothing})",
        "unlabeled_by_audio": "NOT LABELED, by sound {audio}; {why}",
        "audio": "{why}",
        "only_track_of_language": "the only track of its language",
        "not_measured": "not measured",
        "_label": "labeled as {role}",
        "_nothing": "nothing to compare with",
    },
}

# Standard frame-rate conversions (codes of trackforge_core.sync.STANDARD_TEMPOS)
TEMPO_NAMES = {
    "cs": {
        "1:1": "1:1 (Stejné FPS)",
        "25>23.976": "25 -> 23.976 FPS (Zpomalení)",
        "24>23.976": "24 -> 23.976 FPS (Zpomalení)",
        "25>24": "25 -> 24 FPS (Zpomalení)",
        "23.976>25": "23.976 -> 25 FPS (Zrychlení)",
        "24>25": "24 -> 25 FPS (Zrychlení)",
        "23.976>24": "23.976 -> 24 FPS (Zrychlení)",
        "nonstandard": "Nestandardní tempo",
    },
    "en": {
        "1:1": "1:1 (same FPS)",
        "25>23.976": "25 -> 23.976 FPS (slow-down)",
        "24>23.976": "24 -> 23.976 FPS (slow-down)",
        "25>24": "25 -> 24 FPS (slow-down)",
        "23.976>25": "23.976 -> 25 FPS (speed-up)",
        "24>25": "24 -> 25 FPS (speed-up)",
        "23.976>24": "23.976 -> 24 FPS (speed-up)",
        "nonstandard": "non-standard tempo",
    },
}


def _lang(lang):
    return lang if lang in ROLE_TEXT else "cs"


def role_text(role, lang="cs"):
    return ROLE_TEXT[_lang(lang)].get(role, role)


def confidence_text(code, lang="cs"):
    return CONFIDENCE_TEXT[_lang(lang)].get(code, code)


def tempo_name(code, lang="cs"):
    return TEMPO_NAMES[_lang(lang)].get(code, code)


def audio_why(code, metrics, lang="cs"):
    """Text of the audio verdict (the part after 'označeno jako …')."""
    lg = _lang(lang)
    tpl = _AUDIO_WHY[lg].get(code or "", "")
    if "{m}" in tpl:
        m = _METRICS[lg].format(match=metrics["match"] * 100, extra=metrics["extra"] * 100)
        return tpl.format(m=m)
    return tpl


def reason_text(result, lang="cs"):
    """Full reason of a role result (trackforge_core.roles) – the same sentence the desktop app showed."""
    lg = _lang(lang)
    f = _FINAL[lg]
    why = audio_why(result.get("audio_reason") or "", result.get("metrics") or {}, lg)
    label = f["_label"].format(role=role_text(result["label"], lg)) if result.get("label") else ""
    audio = role_text(result["audio"], lg) if result.get("audio") else ""
    code = result.get("reason") or ""
    tpl = f.get(code, code)
    return tpl.format(label=label, why=why, audio=audio, why_or_nothing=why or f["_nothing"])


# Verification by anchors (trackforge_core.verify, 0.35.0-dev.3): why a check failed, measured signals, roles
VERIFY_REASON = {
    "cs": {
        "few_anchors": "málo jednoznačných míst ({measured} z {total}, potřeba aspoň {need})",
        "inconsistent": "jednoznačná místa se neshodují (sedí {ok} z {measured})",
        "spread": "jednoznačná místa jen v jedné části filmu",
        "offset": "zbytkový posun {median:+.0f} ms je nad mezí {limit:.0f} ms",
        "jump": "skok v posunu {size:+.0f} ms kolem {pct:.0f} % filmu",
        "drift": "posun se po filmu mění o {drift:.0f} ms (špatné tempo)",
        "added": "přidávaná stopa nesedí",
    },
    "en": {
        "few_anchors": "too few clear places ({measured} of {total}, at least {need} needed)",
        "inconsistent": "the clear places do not agree ({ok} of {measured} fit)",
        "spread": "clear places only in one part of the film",
        "offset": "residual offset {median:+.0f} ms is above the limit of {limit:.0f} ms",
        "jump": "a jump in the offset of {size:+.0f} ms around {pct:.0f} % of the film",
        "drift": "the offset changes by {drift:.0f} ms along the film (wrong tempo)",
        "added": "an added track does not fit",
    },
}

SIGNAL_NAME = {
    "cs": {"no_center": "bez středu", "side": "L−R", "full": "celý mix", "noise": "šum / smích"},
    "en": {"no_center": "without centre", "side": "L−R", "full": "whole mix", "noise": "noise / laughter"},
}

CHECK_ROLE = {
    "cs": {"reference": "společná stopa", "added": "přidávaná stopa × kvalitní soubor",
           "dub_vs_dub": "přidávaná stopa × stopa stejného jazyka"},
    "en": {"reference": "reference track", "added": "added track × good file",
           "dub_vs_dub": "added track × track of the same language"},
}


def signal_name(method, lang="cs"):
    """Measured signal of an anchor ("no_center+wave" = refined by the waveform)."""
    base, _, wave = (method or "").partition("+")
    txt = SIGNAL_NAME[_lang(lang)].get(base, base)
    return txt + (" + vlna" if wave and _lang(lang) == "cs" else " + wave" if wave else "")


def check_role_text(role, lang="cs"):
    return CHECK_ROLE[_lang(lang)].get(role, role)


def verify_reason_text(check, lang="cs"):
    """Why a check failed (check = dict of CheckResult). Empty for a passed check."""
    code = check.get("reason")
    if not code:
        return ""
    tpl = VERIFY_REASON[_lang(lang)].get(code, code)
    jumps = check.get("jumps") or [{}]
    j = max(jumps, key=lambda x: abs(x.get("size", 0.0)))
    lim = check.get("limits") or {}
    need = lim.get("min_points") or 0
    limit = lim.get("max_median") or 0.0
    return tpl.format(measured=check.get("measured", 0), total=check.get("total", 0), need=need, ok=check.get("ok", 0),
                      median=(check.get("median") or 0.0) * 1000, limit=limit * 1000, size=j.get("size", 0.0) * 1000,
                      pct=j.get("pct", 0.0) * 100, drift=(lim.get("drift") or 0.0) * 1000)


# DTS cores (trackforge_core.dts): reasons why a file was not merged, and phases of the merge
DTS_REASON = {
    "cs": {
        "no_pairs": "nic ke sloučení",
        "probe_failed": "soubor nejde přečíst",
        "ffmpeg_without_dca_core": "FFmpeg neumí vytáhnout jádro DTS (chybí filtr dca_core) – aktualizujte FFmpeg",
        "output_exists": "výstupní soubor už existuje",
        "no_space": "na disku není dost volného místa",
        "read_error": "chyba při čtení originálu – zkuste to později znovu",
        "core_differs": "samostatné jádro není přesná kopie jádra v DTS-HD",
        "core_shifted": "samostatné jádro má stejný zvuk jako jádro v DTS-HD, ale je časově posunuté – jedna ze stop má jinou synchronizaci",
        "track_map_failed": "nesouhlasí seznam stop (mkvmerge × ffprobe)",
        "mux_failed": "mkvmerge nevytvořil výstup",
        "read_error_output": "chyba při čtení výsledku",
        "check_streams": "výsledek má jiné stopy",
        "check_packets": "výsledek se liší od originálu",
        "check_meta": "výsledek má jiné názvy nebo příznaky stop",
        "check_chapters": "výsledek má jiné kapitoly",
        "check_tags": "výsledek má jiné globální tagy",
        "check_attachments": "výsledek má jiné přílohy",
        "source_changed": "originál se mezitím změnil",
        "tool_failed": "nástroj selhal",
        "os_error": "chyba souboru",
        "cancelled": "přerušeno",
    },
    "en": {
        "no_pairs": "nothing to merge",
        "probe_failed": "the file cannot be read",
        "ffmpeg_without_dca_core": "FFmpeg cannot extract the DTS core (bitstream filter dca_core missing) – update FFmpeg",
        "output_exists": "the output file already exists",
        "no_space": "not enough free space on the disk",
        "read_error": "error while reading the original – try again later",
        "core_differs": "the separate core is not an exact copy of the core inside DTS-HD",
        "core_shifted": "the separate core has the same sound as the core inside DTS-HD but is shifted in time – one of the tracks is out of sync",
        "track_map_failed": "track lists do not agree (mkvmerge × ffprobe)",
        "mux_failed": "mkvmerge did not write the output",
        "read_error_output": "error while reading the result",
        "check_streams": "the result has different tracks",
        "check_packets": "the result differs from the original",
        "check_meta": "the result has different track names or flags",
        "check_chapters": "the result has different chapters",
        "check_tags": "the result has different global tags",
        "check_attachments": "the result has different attachments",
        "source_changed": "the original changed meanwhile",
        "tool_failed": "a tool failed",
        "os_error": "file error",
        "cancelled": "cancelled",
    },
}

DTS_PHASE = {
    "cs": {"proof": "ověřuji jádro (čtu celý soubor)", "mux": "skládám bez samostatného jádra (mkvmerge)",
           "check": "kontroluji výsledek (čtu celý soubor)"},
    "en": {"proof": "proving the core (reading the whole file)", "mux": "writing without the separate core (mkvmerge)",
           "check": "checking the result (reading the whole file)"},
}


def dts_reason_text(code, lang="cs"):
    return DTS_REASON[_lang(lang)].get(code or "", code or "")


def dts_phase_text(code, lang="cs"):
    return DTS_PHASE[_lang(lang)].get(code or "", code or "")


def dts_shift_text(shift_ms, lang="cs"):
    """'o 69 ms později' / '69 ms later': how the separate core plays against the same sound in DTS-HD."""
    v = abs(float(shift_ms))
    if _lang(lang) == "cs":
        return f"o {v:.0f} ms " + ("později" if shift_ms > 0 else "dřív")
    return f"{v:.0f} ms " + ("later" if shift_ms > 0 else "earlier")
