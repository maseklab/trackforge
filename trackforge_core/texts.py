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
        "few_apart": "jednoznačně sedí jen málo různých míst ({apart}, potřeba aspoň {need}) – může to být i jiný díl se stejnou znělkou",
        "inconsistent": "jednoznačná místa se neshodují (sedí {ok} z {measured})",
        "spread": "jednoznačná místa nejsou v každé třetině filmu",
        "offset": "zbytkový posun {median:+.0f} ms je nad mezí {limit:.0f} ms",
        "jump": "skok v posunu {size:+.0f} ms kolem {pct:.0f} % filmu",
        "drift": "posun se po filmu mění o {drift:.0f} ms (špatné tempo)",
        "added": "přidávaná stopa nesedí",
        "no_picture": "v jednom ze souborů není video",
        "few_places": "obraz jde jednoznačně porovnat jen na {measured} z {total} míst",
        "picture_differs": "obraz se na různých místech filmu rozchází různě (jiný sestřih)",
    },
    "en": {
        "few_anchors": "too few clear places ({measured} of {total}, at least {need} needed)",
        "few_apart": "only a few different places clearly fit ({apart}, at least {need} needed) – it may even be another episode with the same theme",
        "inconsistent": "the clear places do not agree ({ok} of {measured} fit)",
        "spread": "there are not clear places in every third of the film",
        "offset": "residual offset {median:+.0f} ms is above the limit of {limit:.0f} ms",
        "jump": "a jump in the offset of {size:+.0f} ms around {pct:.0f} % of the film",
        "drift": "the offset changes by {drift:.0f} ms along the film (wrong tempo)",
        "added": "an added track does not fit",
        "no_picture": "one of the files has no video",
        "few_places": "the pictures can be clearly compared only at {measured} of {total} places",
        "picture_differs": "the pictures differ by another offset at different places (another cut)",
    },
}

SIGNAL_NAME = {
    "cs": {"no_center": "bez středu", "side": "L−R", "full": "celý mix", "noise": "šum / smích"},
    "en": {"no_center": "without centre", "side": "L−R", "full": "whole mix", "noise": "noise / laughter"},
}

CHECK_ROLE = {
    "cs": {"reference": "společná stopa", "added": "přidávaná stopa × kvalitní soubor",
           "dub_vs_dub": "přidávaná stopa × stopa stejného jazyka",
           "added_vs_bad_ref": "přidávaná stopa × originál z jejího souboru", "picture": "obraz obou souborů"},
    "en": {"reference": "reference track", "added": "added track × good file",
           "dub_vs_dub": "added track × track of the same language",
           "added_vs_bad_ref": "added track × original of its own file", "picture": "pictures of both files"},
}

# What is known about an added track (trackforge_core.added): {where} = against what it was seen
ADDED_VERDICT = {
    "cs": {
        "fits": "sedí",
        "offset": "je celá posunutá stejně, ale ani po přičtení posunu nesedí",
        "drifts": "plave: posun se {where} po filmu plynule mění",
        "jumps": "skáče: posun se {where} mění skokem",
        "contradiction": "sedí na originál ze svého souboru, ale proti kvalitnímu filmu jednoznačná místa ukazují jiný posun",
        "unmeasurable": "nejde změřit (málo jednoznačných míst) – může sedět, ale nic to nepotvrdilo",
    },
    "en": {
        "fits": "fits",
        "offset": "has the same offset all along, but does not fit even with the offset added",
        "drifts": "drifts: its offset changes slowly along the film {where}",
        "jumps": "jumps: its offset changes in steps {where}",
        "contradiction": "fits the original of its own file, but clear places against the good film show another offset",
        "unmeasurable": "cannot be measured (too few clear places) – it may fit, but nothing confirmed it",
    },
}
ADDED_WHERE = {"cs": {"good": "proti kvalitnímu filmu", "own": "už proti originálu ze svého souboru"},
               "en": {"good": "against the good film", "own": "even against the original of its own file"}}
ADDED_VIA = {
    "cs": {"direct": "přímo proti kvalitnímu filmu",
           "dub_file": "přes originál ze svého souboru (kvalitní film má jiný mix, přímo se měřit nedá)"},
    "en": {"direct": "directly against the good film",
           "dub_file": "over the original of its own file (the good film has another mix and cannot be measured directly)"},
}


REPAIR_ERROR = {
    "cs": {
        "format": "bez převodu umím opravit jen AC-3 a E-AC-3 bez Atmosu ({detail})",
        "tempo": "dabing se zároveň natahuje na jiné tempo, to dohromady zatím neumím",
        "few_places": "posun se dá spolehlivě změřit jen na {detail} místech",
        "hole": "{detail} minut v kuse se posun nedá změřit",
        "cut": "posun skočí o {detail} s – to je jiný sestřih, ten zatím neopravuji",
        "too_many": "bylo by potřeba {detail} zásahů, to už není jen posunutý dabing",
        "read_error": "chyba při čtení stopy",
        "frames": "nová stopa nesouhlasí s původní rámec po rámci",
        "check": "opravená stopa při kontrole neseděla ({detail}), proto ji nepoužívám",
        "tool": "nástroj selhal ({detail})",
    },
    "en": {
        "format": "only AC-3 and E-AC-3 without Atmos can be repaired without encoding ({detail})",
        "tempo": "the dub also gets another tempo, both together cannot be done yet",
        "few_places": "the offset can be measured only at {detail} places",
        "hole": "the offset cannot be measured for {detail} minutes in a row",
        "cut": "the offset jumps by {detail} s – that is another cut of the film, which is not repaired yet",
        "too_many": "{detail} changes would be needed, that is not just a badly timed dub",
        "read_error": "error while reading the track",
        "frames": "the new track does not agree with the original one frame by frame",
        "check": "the repaired track did not fit when measured again ({detail}), so it is not used",
        "tool": "a tool failed ({detail})",
    },
}


def repair_error_text(result, lang="cs"):
    """Why a track could not be repaired (dict of AddedTrack). Empty = it was not tried."""
    code = result.get("repair_error")
    return REPAIR_ERROR[_lang(lang)].get(code, code).format(detail=result.get("repair_detail") or "") if code else ""


def unsure_text(result, lang="cs"):
    """Stretches of a repaired track that have to be heard, because the place of a jump is a guess there (dict of AddedTrack)."""
    def at(t):
        return f"{int(t) // 3600}:{int(t) // 60 % 60:02d}:{int(t) % 60:02d}"
    places = ", ".join(f"{at(x['from'])}–{at(x['to'])} ({x['jump'] * 1000:+.0f} ms)" for x in result.get("unsure") or [])
    if not places:
        return ""
    return (f"přesné místo skoku tu nejde určit, poslechněte si: {places}" if _lang(lang) == "cs" else
            f"the exact place of a jump cannot be found here, listen to: {places}")


def added_text(result, lang="cs"):
    """One sentence about an added track (dict of AddedTrack): how it was verified, or what is wrong with it."""
    lg = _lang(lang)
    if result.get("repaired"):
        what = (result.get("inserted") or 0, result.get("dropped") or 0, len(result.get("edits") or []), (result.get("share") or 0) * 100)
        more = unsure_text(result, lg)
        return (("opravena bez převodu: počet zásahů {2} (vložené tiché rámce: {0}, vynechané: {1}), při kontrole sedí na {3:.0f} % míst" if lg == "cs" else
                 "repaired without encoding: number of changes {2} (silent frames in: {0}, frames out: {1}), it fits at {3:.0f} % of the places")
                .format(*what)) + (f"; {more}" if more else "")
    if not result.get("ok"):
        return ADDED_VERDICT[lg].get(result.get("verdict"), "?").format(where=ADDED_WHERE[lg].get(result.get("where"), ""))
    out = ("sedí, ověřeno " if lg == "cs" else "fits, verified ") + ADDED_VIA[lg].get(result.get("via"), "")
    if result.get("extra"):
        ms = result["extra"] * 1000
        out += f"; má vlastní stálý posun, přičítám {ms:+.0f} ms" if lg == "cs" else f"; it has an offset of its own, {ms:+.0f} ms is added"
    return out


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
    lim = check.get("limits") or {}
    need = lim.get("min_points") or 0
    if code == "few_anchors" and need > 5 and check.get("ok", 0) >= 3:      # an episode, and the few places that fit say the same
        code = "few_apart"
    tpl = VERIFY_REASON[_lang(lang)].get(code, code)
    jumps = check.get("jumps") or [{}]
    j = max(jumps, key=lambda x: abs(x.get("size", 0.0)))
    limit = lim.get("max_median") or 0.0
    return tpl.format(measured=check.get("measured", 0), total=check.get("total", 0), need=need, ok=check.get("ok", 0),
                      median=(check.get("median") or 0.0) * 1000, limit=limit * 1000, size=j.get("size", 0.0) * 1000,
                      pct=j.get("pct", 0.0) * 100, drift=(lim.get("drift") or 0.0) * 1000, apart=lim.get("apart") or 0)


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
        "needs_confirmation": "čeká na potvrzení – odebrání posunutého jádra",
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
        "needs_confirmation": "waiting for a confirmation – removal of a shifted core",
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
    "cs": {"proof": "ověřuji jádro (čtu celý soubor)", "control": "porovnávám DTS-HD i jádro s kontrolní stopou (jiná stopa téhož jazyka)",
           "mux": "skládám bez samostatného jádra (mkvmerge)", "check": "kontroluji výsledek (čtu celý soubor)"},
    "en": {"proof": "proving the core (reading the whole file)",
           "control": "comparing DTS-HD and the core with the control track (another track of the same language)",
           "mux": "writing without the separate core (mkvmerge)", "check": "checking the result (reading the whole file)"},
}

# The control track of a shifted DTS core (CLAUDE.md 8.6): information for the confirmation, it decides nothing
DTS_CONTROL = {
    "cs": {
        "agrees_hd": "hraje shodně s DTS-HD, jádro ne (jen informace – mohla vzniknout z DTS-HD)",
        "agrees_core": "hraje shodně s jádrem, ne s DTS-HD – buď vznikla ze stejného staršího zvuku jako jádro, nebo je mimo "
                       "DTS-HD: po odebrání zkontrolujte synchronizaci filmu",
        "unclear": "nehraje jednoznačně ani s DTS-HD, ani s jádrem",
        "few_points": "málo míst s jasnou shodou",
        "unreliable": "měření neopakuje posun známý z rámců – nedá se na něj spolehnout",
        "no_track": "v souboru není jiná stopa téhož jazyka",
    },
    "en": {
        "agrees_hd": "plays with DTS-HD, the core does not (information only – it may have been made from DTS-HD)",
        "agrees_core": "plays with the core, not with DTS-HD – either it was made from the same older sound as the core, or "
                       "DTS-HD is out of sync: check the sync of the film after the removal",
        "unclear": "clearly plays with neither DTS-HD nor the core",
        "few_points": "too few places with a clear match",
        "unreliable": "the measurement does not repeat the shift known from the frames – not trusted",
        "no_track": "no other track of the same language in the file",
    },
}


def dts_reason_text(code, lang="cs"):
    return DTS_REASON[_lang(lang)].get(code or "", code or "")


def dts_phase_text(code, lang="cs"):
    return DTS_PHASE[_lang(lang)].get(code or "", code or "")


def dts_control_text(control, lang="cs"):
    """The control track in one sentence, from MergeResult.control or a proposal (track, finding)."""
    cs = _lang(lang) == "cs"
    txt = DTS_CONTROL[_lang(lang)].get(control.get("finding") or "", control.get("finding") or "")
    if control.get("track") is None:
        return ("kontrolní stopa: " if cs else "control track: ") + txt
    return (f"kontrolní stopa [{control['track']}] " if cs else f"control track [{control['track']}] ") + txt


def dts_core_shift_text(prop, lang="cs"):
    """How the separate core plays against DTS-HD: 'hraje o 69 ms dřív než DTS-HD' / 'od 30:35 hraje o 11 ms dřív než
    DTS-HD (do té doby stejně)'; more changes: their number and the range."""
    cs = _lang(lang) == "cs"
    segs = sorted(prop.get("segments") or [], key=lambda g: g["start"])
    if prop.get("shift_ms") is not None:
        sh = dts_shift_text(prop["shift_ms"], lang)
        return f"hraje {sh} než DTS-HD" if cs else f"plays {sh} than DTS-HD"
    if len(segs) == 2 and abs(segs[0]["shift_ms"]) < 0.5:
        t = segs[1]["start"]
        at = f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{int(t % 60):02d}" if t >= 3600 else f"{int(t // 60)}:{int(t % 60):02d}"
        sh = dts_shift_text(segs[1]["shift_ms"], lang)
        return (f"od {at} hraje {sh} než DTS-HD (do té doby stejně)" if cs else
                f"from {at} it plays {sh} than DTS-HD (the same until then)")
    lo, hi = min(g["shift_ms"] for g in segs), max(g["shift_ms"] for g in segs)
    rng = f"{lo:+.0f} … {hi:+.0f} ms"
    return (f"je proti DTS-HD posunuté, posun se po filmu mění ({len(segs)} částí, {rng})" if cs else
            f"is shifted against DTS-HD and the shift changes along the film ({len(segs)} parts, {rng})")


def dts_proposal_text(prop, lang="cs"):
    """The proposal in one sentence (state in the list, the confirmation, the log)."""
    head = f"odebrat jádro [{prop['core']}]" if _lang(lang) == "cs" else f"remove the core [{prop['core']}]"
    return f"{head} – {dts_core_shift_text(prop, lang)}"


def dts_proposal_notes(prop, lang="cs"):
    """What to know before the confirmation: [(warning?, sentence)]."""
    cs = _lang(lang) == "cs"
    out = []
    if prop.get("plays_core"):
        shifts = [prop["shift_ms"]] if prop.get("shift_ms") is not None else [g["shift_ms"] for g in prop.get("segments") or []]
        ms = max(shifts, key=abs) if shifts else 0.0
        upto = "" if len(shifts) == 1 else ("až " if cs else "up to ")
        sh = dts_shift_text(-ms, lang)
        out.append((True, f"přehrávač teď jako první vybírá jádro; po odebrání zahraje DTS-HD, takže zvuk bude hrát {upto}{sh} než dosud"
                    if cs else f"players start with the core now; after the removal they play DTS-HD, so the sound will be {upto}{sh} than before"))
    if prop.get("not_found"):
        n = prop["not_found"]
        out.append((True, f"v DTS-HD chybí {n} z rámců jádra ({n * 10.67:.0f} ms zvuku)" if cs else
                    f"{n} of the core frames missing in DTS-HD ({n * 10.67:.0f} ms of sound)"))
    out.append((prop.get("finding") == "agrees_core", dts_control_text(prop, lang)))
    return out


def dts_segments_text(segments, duration, lang="cs"):
    """'0–50 % stejně, 50–100 % o 10,7 ms dřív' – the shift of the core against DTS-HD by parts of the film."""
    cs = _lang(lang) == "cs"
    parts = []
    segs = sorted(segments or [], key=lambda g: g["start"])
    for k, g in enumerate(segs):
        a = 0.0 if k == 0 else g["start"]
        b = duration if k == len(segs) - 1 else g["end"]
        rng = f"{100.0 * a / duration:.0f}–{100.0 * b / duration:.0f} %" if duration else f"{a:.0f}–{b:.0f} s"
        sh = g["shift_ms"]
        if abs(sh) < 0.5:
            val = "stejně" if cs else "same time"
        else:
            val = dts_shift_text(sh, lang)
        parts.append(f"{rng} {val}")
    return ", ".join(parts)


def dts_shift_text(shift_ms, lang="cs"):
    """'o 69 ms později' / '69 ms later': how the separate core plays against the same sound in DTS-HD."""
    v = abs(float(shift_ms))
    num = f"{v:.0f}" if v >= 20 or abs(v - round(v)) < 0.05 else f"{v:.1f}"
    if _lang(lang) == "cs":
        return f"o {num.replace('.', ',')} ms " + ("později" if shift_ms > 0 else "dřív")
    return f"{num} ms " + ("later" if shift_ms > 0 else "earlier")


# ---------------------------------------------------------------------------------------------------
# The tool set (trackforge_core.toolset)

_TOOLSET_STEP = {
    "cs": {"download": "stahuji", "check": "ověřuji kontrolní součet", "unpack": "rozbaluji", "trial": "zkouším spustit"},
    "en": {"download": "downloading", "check": "checking the SHA-256", "unpack": "unpacking", "trial": "starting for a trial"},
}

_TOOLSET_ERROR = {
    "cs": {
        "platform": "pro tento systém sada není, použijte vlastní FFmpeg a MKVToolNix",
        "network": "sadu se nepodařilo stáhnout",
        "checksum": "stažený soubor je poškozený nebo jiný (nesedí kontrolní součet), nic se nezměnilo",
        "file": "soubor není sada nástrojů této verze TrackForge pro tento systém",
        "archive": "archiv sady nejde rozbalit",
        "trial": "nové nástroje se nepodařilo spustit, nic se nezměnilo",
        "space": "na disku není dost místa, potřeba je aspoň",
        "disk": "chyba při zápisu na disk",
        "missing": "sada nástrojů není nainstalovaná (tools install)",
    },
    "en": {
        "platform": "there is no set for this system, use your own FFmpeg and MKVToolNix",
        "network": "the set could not be downloaded",
        "checksum": "the downloaded file is damaged or different (SHA-256 does not match), nothing has changed",
        "file": "the file is not the tool set of this version of TrackForge for this system",
        "archive": "the archive of the set cannot be unpacked",
        "trial": "the new tools did not start, nothing has changed",
        "space": "not enough space on the disk, needed at least",
        "disk": "error while writing to the disk",
        "missing": "the tool set is not installed (tools install)",
    },
}


def toolset_step(code, lang="cs"):
    return _TOOLSET_STEP[lang].get(code, code)


def toolset_error(code, detail="", lang="cs"):
    text = _TOOLSET_ERROR[lang].get(code, code)
    if not detail:
        return text
    return f"{text} {detail}" if code == "space" else f"{text} ({detail})"


MUX_ERRORS = {
    "output_is_source": {"cs": "Výsledek nejde uložit přes zdrojový soubor. Zvolte jiný název nebo složku.",
                         "en": "The result cannot be written over a source file. Choose another name or folder."},
    "no_output": {"cs": "Nástroj nevytvořil výstupní soubor.", "en": "The tool did not write the output file."},
    "stretch_failed": {"cs": "FFmpeg nevytvořil zvukovou stopu s upraveným tempem.",
                       "en": "FFmpeg did not write the audio track with the new tempo."},
    "audio_gap": {"cs": "Zvuková stopa ve výsledku začíná příliš pozdě, Plex by film nepřevedl.",
                  "en": "An audio track of the result begins too late, Plex could not transcode the film."},
    "gap_failed": {"cs": "Začátek zvukové stopy se nepodařilo doplnit tichem.",
                   "en": "The start of an audio track could not be filled with silence."},
    "replace_failed": {"cs": "Hotový soubor nejde uložit na své místo, nejspíš ho má otevřený jiný program. Původní soubor zůstal beze změny.",
                       "en": "The finished file could not take its place, another program probably has it open. The older file was left as it was."},
    "no_video": {"cs": "V souboru nejde najít obraz (mkvmerge).", "en": "No video was found in the file (mkvmerge)."},
    "track_map": {"cs": "FFprobe a mkvmerge vidí v souboru jiné stopy, nic se nemění.", "en": "FFprobe and mkvmerge see other tracks in the file, nothing is changed."},
    "read_error": {"cs": "Film se nepodařilo celý přečíst.", "en": "The whole film could not be read."},
    "compose_failed": {"cs": "Dabing se nepodařilo složit po částech.", "en": "The dub could not be put together from its parts."},
    "sync_check": {"cs": "Kontrola hotového filmu: dabing není tam, kde má být. Film se nezveřejnil.",
                   "en": "Check of the finished film: the dub is not where it should be. The film was not given out."},
    "empty_track": {"cs": "Jedna zvuková stopa by ve výsledku byla prázdná. Film se nezveřejnil.", "en": "An audio track of the result would be empty. The film was not given out."},
    "dub_silent": {"cs": "Kontrola hotového filmu: dabing v něm není slyšet. Film se nezveřejnil.",
                   "en": "Check of the finished film: the dub cannot be heard in it. The film was not given out."},
    "file_gone": {"cs": "Vybraný soubor s titulky nebo zvukem už na svém místě není. Film se bez něj neskládá.",
                  "en": "The chosen file with subtitles or sound is no longer in its place. The film is not made without it."},
    "file_empty": {"cs": "Ve vybraném souboru s titulky se nedá nic přečíst. Film se bez nich neskládá.",
                   "en": "Nothing can be read in the chosen file with subtitles. The film is not made without them."},
    "file_changed": {"cs": "Soubor s titulky se od srovnání změnil. Srovnejte ho znovu.", "en": "The file with subtitles changed since it was fitted. Fit it again."},
    "repaired_gone": {"cs": "Opravená zvuková stopa už na disku není. Změřte dvojici znovu.", "en": "The repaired audio track is no longer on the disk. Measure the pair again."},
}


def mux_error_text(code, detail="", lang="cs"):
    """trackforge_core.mux.MuxError as a sentence."""
    text = MUX_ERRORS.get(code, {}).get(lang) or code
    return f"{text} ({detail})" if detail else text


STEPS = {
    "gap.read": {"cs": "čtu celý film", "en": "reading the whole film"},
    "gap.fill": {"cs": "doplňuji ticho", "en": "filling with silence"},
    "gap.merge": {"cs": "zapisuji nový soubor", "en": "writing the new file"},
    "gap.check": {"cs": "kontroluji výsledek (čtu celý soubor)", "en": "checking the result (reading the whole file)"},
    "dts.scan.again": {"cs": "nenačetl se včas, zkouším znovu", "en": "not read in time, trying again"},
    "work.copy": {"cs": "vytvářím pracovní kopii", "en": "making a working copy"},
    "upkeep.check": {"cs": "porovnávám výsledek s původním filmem", "en": "comparing the result with the film"},
    "start.look": {"cs": "hledám posun", "en": "looking for the offset"},
    "start.found": {"cs": "ověřuji posun po celé délce", "en": "verifying the offset over the whole film"},
    "stray.look": {"cs": "poslouchám začátek a konec filmu", "en": "listening to the beginning and the end of the film"},
    "prescan.start": {"cs": "zkouším převod mezi 25 a 24 snímky", "en": "trying a conversion between 25 and 24 frames"},
    "radar.point": {"cs": "hledám posun", "en": "looking for the offset"},
    "candidate": {"cs": "ověřuji posun po celé délce", "en": "verifying the offset over the whole film"},
    "verify.result": {"cs": "ověřuji posun po celé délce", "en": "verifying the offset over the whole film"},
    "picture.start": {"cs": "porovnávám obraz", "en": "comparing the picture"},
    "repair.start": {"cs": "opravuji dabing, který plave nebo skáče", "en": "repairing a dub that drifts or jumps"},
    "repair.read": {"cs": "čtu obě zvukové stopy celé", "en": "reading both audio tracks"},
    "repair.check": {"cs": "měřím opravenou stopu", "en": "measuring the repaired track"},
    "mux.stretch": {"cs": "měním tempo dabingu", "en": "changing the tempo of the dub"},
    "mux.merge": {"cs": "skládám film", "en": "putting the film together"},
    "plan.take": {"cs": "vytahuji vynucené titulky", "en": "taking out the forced captions"},
    "fallback.encode": {"cs": "vyrábím záložní stopu", "en": "making the fallback track"},
    "fallback.merge": {"cs": "vkládám záložní stopu", "en": "adding the fallback track"},
    "whole.listen": {"cs": "poslouchám oba filmy od začátku do konce", "en": "listening to both films from the beginning to the end"},
    "whole.find": {"cs": "hledám části filmu v dabingu", "en": "looking for the parts of the film in the dub"},
    "whole.look": {"cs": "hledám místa střihu podle obrazu", "en": "looking for the cuts in the picture"},
    "whole.see": {"cs": "zvuk nestačí, porovnávám obraz obou filmů od začátku do konce",
                  "en": "the sound is not enough, comparing the pictures of both films from the beginning to the end"},
    "compose.start": {"cs": "skládám dabing podle filmu", "en": "putting the dub together by the film"},
    "compose.pitch": {"cs": "zjišťuji výšku zvuku", "en": "finding out the pitch of the sound"},
    "retime.start": {"cs": "posouvám titulky", "en": "moving the subtitles"},
    "make.check": {"cs": "měřím dabing v hotovém filmu", "en": "measuring the dub in the finished film"},
    "maps.check": {"cs": "měřím části filmu", "en": "measuring the parts of the film"},
    "ocr.take": {"cs": "vytahuji titulky z filmu (čte se celý)", "en": "taking the subtitles out of the film (all of it is read)"},
    "ocr.read": {"cs": "čtu obrázkové titulky ({lang})", "en": "reading the picture subtitles ({lang})"},
    "ocr.add": {"cs": "přidávám text titulků do filmu", "en": "adding the text of the subtitles to the film"},
    "captions.index": {"cs": "čtu časy titulků ve filmu", "en": "reading the times of the subtitles in the film"},
    "captions.read": {"cs": "vytahuji titulky z filmu (čte se celý)", "en": "taking the subtitles out of the film (all of it is read)"},
    "captions.listen": {"cs": "poslouchám řeč ve filmu", "en": "listening to the speech in the film"},
    "captions.fit": {"cs": "srovnávám titulky s filmem", "en": "fitting the subtitles to the film"},
    "quality": {"cs": "poslouchám, jak dobrý je zvuk dabingu", "en": "listening to how good the sound of the dub is"},
    "alike.film": {"cs": "poslouchám kousky filmů ({n} z {of})", "en": "listening to pieces of the films ({n} of {of})"},
    "alike.dub": {"cs": "poslouchám soubory s dabingem ({n} z {of})", "en": "listening to the files with a dub ({n} of {of})"},
    "alike.whole": {"cs": "porovnávám celé filmy ({n} z {of})", "en": "comparing whole films ({n} of {of})"},
    "recording.copy": {"cs": "přepisuji soubor do MKV, obraz ani zvuk se nemění", "en": "writing the file as an MKV, picture and sound stay as they are"},
    "probe.unread": {"cs": "tuhle stopu nahrávky MKVToolNix neumí přečíst, do filmu se dát nedá:", "en": "MKVToolNix cannot read this track of the recording, it cannot go into the film:"},
    "listen.audio": {"cs": "poslouchám zvukové stopy", "en": "listening to the audio tracks"},
    "listen.subs": {"cs": "čtu titulky (celý soubor)", "en": "reading the subtitles (the whole file)"},
}

FINISH_STEPS = {
    "fallback": {"cs": "záložní zvuková stopa", "en": "fallback audio track"},
    "forced": {"cs": "hledám vynucené titulky", "en": "looking for forced captions"},
    "text": {"cs": "obrázkové titulky jako text", "en": "picture subtitles as text"},
    "ass": {"cs": "převádím ASS na SRT", "en": "converting ASS to SRT"},
    "empty": {"cs": "hledám prázdné titulky", "en": "looking for empty subtitles"},
    "dedup": {"cs": "hledám titulky uložené dvakrát", "en": "looking for subtitles stored twice"},
    "mark": {"cs": "opravuji označení stop", "en": "correcting the labels of the tracks"},
    "clean": {"cs": "uklízím hlavičku a přílohy", "en": "cleaning the header and attachments"},
    "tags": {"cs": "zapisuji údaje o filmu", "en": "writing the tags"},
    "style": {"cs": "pořadí a názvy stop", "en": "order and names of the tracks"},
}

CHECK_PROBLEMS = {
    "missing": {"cs": "výsledný soubor chybí nebo je prázdný", "en": "the resulting file is missing or empty"},
    "duration": {"cs": "u výsledku nejde zjistit délka", "en": "the duration of the result cannot be read"},
    "no_video": {"cs": "ve výsledku není obraz", "en": "the result has no video"},
    "no_audio": {"cs": "ve výsledku není zvuk", "en": "the result has no audio"},
    "packets": {"cs": "ve výsledku by se změnilo i to, co mělo zůstat", "en": "the result would also change what was meant to stay"},
    "step_fallback": {"cs": "nepodařilo se vyrobit záložní zvukovou stopu", "en": "the fallback audio track could not be made"},
    "step_forced": {"cs": "nepodařilo se vytáhnout vynucené titulky", "en": "the forced captions could not be taken out"},
    "step_text": {"cs": "nepodařilo se přidat přečtené titulky", "en": "the subtitles that were read could not be added"},
    "step_ass": {"cs": "nepodařilo se převést titulky ASS", "en": "the ASS subtitles could not be converted"},
    "step_empty": {"cs": "nepodařilo se odebrat prázdné titulky", "en": "the empty subtitles could not be removed"},
    "step_dedup": {"cs": "nepodařilo se odebrat titulky uložené dvakrát", "en": "the duplicate subtitles could not be removed"},
    "step_mark": {"cs": "nepodařilo se opravit označení stop", "en": "the labels of the tracks could not be corrected"},
    "step_clean": {"cs": "nepodařilo se uklidit hlavičku souboru", "en": "the header of the file could not be cleaned"},
    "step_style": {"cs": "nepodařilo se změnit pořadí nebo názvy stop", "en": "the order or names of the tracks could not be changed"},
}


def quality_text(q, lang="cs"):
    """quality.measure as a short line: how high the sound reaches, what is really in its channels, noise."""
    lang = _lang(lang)
    if not q:
        return ""
    cs = lang == "cs"
    top = f"{q['top_khz']:.1f}".replace(".", ",") if cs else f"{q['top_khz']:.1f}"
    out = [f"zvuk do {top} kHz" if cs else f"sound up to {top} kHz"]
    named = {1: "mono", 2: "stereo", 6: "5.1", 8: "7.1"}.get(q["channels"])
    if q["spread"]:
        out.append("prostorové kanály jsou jen kopie předních" if cs else "the surrounds only repeat the front")
    elif named and named != q["layout"]:
        out.append(f"ve skutečnosti {q['layout']}" if cs else f"really {q['layout']}")
    else:
        out.append(q["layout"])
    if q["noise_db"] is not None and q["noise_db"] < 40:
        out.append(f"šum jen {q['noise_db']:.0f} dB pod hlasitými místy" if cs else f"noise only {q['noise_db']:.0f} dB under the loud places")
    if q["clipped"] > 2e-5:
        out.append("přebuzený" if cs else "overdriven")
    return ", ".join(out)


def step_text(ev, lang="cs"):
    """An event of a long job as a short line for a terminal, "" = nothing to show."""
    code, lang = ev.get("code"), _lang(lang)
    if code == "dts.merge.phase":
        return dts_phase_text(ev.get("phase"), lang)
    if code == "finish.step":
        return FINISH_STEPS.get(ev.get("step"), {}).get(lang, "")
    text = STEPS.get(code, {}).get(lang, "")
    if code in ("gap.fill", "probe.unread"):
        text += f" [{ev['idx']}] {ev['lang']} {ev['codec']}"
    return text.format(n=ev.get("n", ""), of=ev.get("of", "")) if "{n}" in text else text


def scan_error_text(error, lang="cs"):
    """FileScan.error of the DTS analysis as a sentence."""
    if error == "timeout":
        return ("nenačetl se do 2 minut – pomalý nebo přerušený síťový disk, zkuste ho analyzovat znovu" if _lang(lang) == "cs"
                else "not read within 2 minutes – slow or broken network drive, analyse it again")
    return error


# A dub measured over the whole film (trackforge_core.parts, 0.36.0-dev.3)
MAP_REASONS = {
    "cs": {
        "not_found": "tahle stopa v dobrém filmu není: je z jiného filmu, nebo ji nejde porovnat",
        "little": "z dabingu by bylo jen {share:.0f} % filmu",
        "few_places": "jen {clear} jednoznačných míst",
        "scatter": "jednoznačná místa se rozcházejí, na svém místě je jen {share:.0f} % z nich",
        "hole": "mezi {start} a {end} není jediné jednoznačné místo",
        "unsure": "{n} je potřeba poslechnout, měření tam není jisté",
        "picture": "dabing je srovnaný podle obrazu, hudba a ruchy obou filmů nemají nic společného{voices} – poslechněte si pár míst",
    },
    "en": {
        "not_found": "this track is not in the good film: it is from another film, or it cannot be compared",
        "little": "the dub would cover only {share:.0f} % of the film",
        "few_places": "only {clear} clear places",
        "scatter": "the clear places do not agree, only {share:.0f} % of them are where they should be",
        "hole": "there is no clear place between {start} and {end}",
        "unsure": "{n} should be listened to, the measurement is not certain there",
        "picture": "the dub was placed by the picture, music and effects of the films have nothing in common{voices} – listen to a few places",
    },
}
_FORMS = {
    "part": {"cs": ("část", "části", "částí"), "en": ("part", "parts", "parts")},
    "join": {"cs": ("přechod", "přechody", "přechodů"), "en": ("join", "joins", "joins")},
}


def count_text(n, what, lang="cs"):
    """5 částí, 2 části, 1 část"""
    f = _FORMS[what][_lang(lang)]
    return f"{n} {f[0] if n == 1 else f[1] if n < 5 else f[2]}"


def clock(t):
    """Seconds as 1:02:03 or 2:03"""
    t = int(round(t))
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def size_text(n, lang="cs"):
    """3,2 GB, 512 MB, 40 kB – counted as Windows does"""
    for unit, k in (("GB", 1 << 30), ("MB", 1 << 20)):
        if n >= k:
            x = f"{n / k:.1f}" if n < 100 * k and unit == "GB" else f"{n / k:.0f}"
            return f"{x.replace('.', ',') if _lang(lang) == 'cs' else x} {unit}"
    return f"{max(1, round(n / 1024))} kB"


def length_text(t, lang="cs"):
    """0,4 s, 12 s, 3 min 20 s"""
    if t < 10:
        return f"{t:.1f} s".replace(".", "," if _lang(lang) == "cs" else ".")
    return f"{t:.0f} s" if t < 90 else f"{int(t) // 60} min {int(t) % 60} s"


def map_reason_text(message, lang="cs"):
    """Why a map is not verified (parts.judge)."""
    m = message or {}
    text = MAP_REASONS[_lang(lang)].get(m.get("reason") or "", m.get("reason") or "")
    voices = ("" if not m.get("voices") else ", jen postavy mluví ve stejnou dobu" if _lang(lang) == "cs" else ", only the people speak at the same time")
    return text.format(share=(m.get("share") or 0) * 100, clear=m.get("clear", 0), start=clock(m.get("from") or 0), end=clock(m.get("to") or 0),
                       n=count_text(len(m.get("places") or []), "join", lang), voices=voices)


def offset_text(ms):
    """-1156 → −1 156 ms, -240000 → −240 000 ms (−4 min 0 s)"""
    out = f"{ms:+,.0f}".replace(",", " ").replace("-", "−") + " ms"
    a = round(abs(ms) / 1000)
    return out + (f" ({out[0]}{a // 60} min {a % 60} s)" if a >= 60 else "")


def map_text(m, lang="cs", via=""):
    """What a map says in one sentence. m: align.Map as data; via: what led to it (parts.measure)"""
    cs = _lang(lang) == "cs"
    ps = m.get("parts") or []
    if not ps:
        return MAP_REASONS[_lang(lang)]["not_found"]
    ms = offset_text(ps[0]["delay"] * 1000)
    seen = via == "picture"
    if len(ps) == 1:
        return (f"celý dabing na jednom místě{' (podle obrazu)' if seen else ''}, posun {ms}" if cs
                else f"the whole dub in one place{' (by the picture)' if seen else ''}, offset {ms}")
    missing = sum(max(0.0, j["b"] - j["a"]) for j in m["joins"])
    extra = sum(max(0.0, (j["d"] - j["c"])) / m["tempo"] for j in m["joins"])
    out = [count_text(len(ps), "part", lang)]
    if missing > 0.35:
        out.append(f"v dabingu chybí {length_text(missing, lang)} filmu" if cs else f"{length_text(missing, lang)} of the film are not in the dub")
    if extra > 0.35:
        out.append(f"{length_text(extra, lang)} dabingu ve filmu není" if cs else f"{length_text(extra, lang)} of the dub are not in the film")
    return ("jiný sestřih" if cs else "another cut") + ((" (podle obrazu)" if cs else " (by the picture)") if seen else "") + ": " + ", ".join(out)


# The dub of a finished film compared with the original next to it (trackforge_core.own, 0.36.0-dev.4)
def _off_text(s, lang):
    """+0.36 → plays 360 ms early"""
    cs, a = lang == "cs", abs(s)
    size = f"{a * 1000:.0f} ms" if a < 1 else length_text(a, lang)
    return f"o {size} {'dřív' if s > 0 else 'později'}" if cs else f"{size} {'early' if s > 0 else 'late'}"


def own_text(t, lang="cs"):
    """How one dub fits (own.check): a sentence without the name of the track."""
    from .own import FITS, MOVED, SPEED, UNKNOWN, off_places
    lang = _lang(lang)
    cs = lang == "cs"
    if t["status"] == UNKNOWN:
        return ("nejde ověřit, s originálem má málo společné hudby a ruchů" if cs else "cannot be verified, it shares too little music and effects with the original")
    if t["status"] == FITS or not t.get("map"):
        return ("sedí" if cs else "fits") + (f" ({t['worst_ms']} ms)" if t.get("worst_ms") else "")
    rows = off_places(t["map"])
    if t["status"] == MOVED:
        return f"celý hraje {_off_text(rows[0][2], lang)}" if cs else f"all of it plays {_off_text(rows[0][2], lang)}"
    if t["status"] == SPEED:
        a, b = rows[0][2], rows[-1][3]
        return (f"postupně se rozchází: na začátku hraje {_off_text(a, lang)}, na konci {_off_text(b, lang)}" if cs else
                f"it drifts: {_off_text(a, lang)} at the beginning, {_off_text(b, lang)} at the end")
    seen = [f"od {clock(a)} {_off_text(x, lang)}" if cs else f"from {clock(a)} {_off_text(x, lang)}" for a, _b, x, _y in rows[:4]]
    n = len(rows) - 1
    return ((f"posouvá se na {n} {'místě' if n == 1 else 'místech'}: " if cs else f"it moves in {n} {'place' if n == 1 else 'places'}: ") + ", ".join(seen) +
            (f" … ({'celkem' if cs else 'in all'} {count_text(len(rows), 'part', lang)})" if len(rows) > 4 else ""))


OWN_REASONS = {
    "own_unsure": {"cs": "dabing se nepodařilo srovnat s jistotou, otevřete film v Dabingu a poslechněte si označená místa",
                   "en": "the dub could not be put in place for certain, open the film in Dubbing and listen to the marked places"},
}


def own_reason_text(code, lang="cs"):
    if (code or "").startswith("check:"):
        return check_problem_text(code[6:], lang)
    return OWN_REASONS.get(code, {}).get(_lang(lang)) or code


def own_fixed_texts(r, lang="cs"):
    """What own.repair did: [{"text", "warn"}]"""
    lang, out = _lang(lang), []
    cs = lang == "cs"
    for x in r.get("fixed") or []:
        name = f"[{x['track']}] {x['lang']}"
        if x["how"] == "parts":
            out += _composed_texts(x["made"], lang)
            continue
        if x["how"] == "delay":
            ms = f"{x['ms']:+,d}".replace(",", " ").replace("-", "−")
            text = f"posunutý o {ms} ms" if cs else f"moved by {ms} ms"
        else:
            n = x["edits"]
            text = f"srovnaný bez ztráty kvality na {n} {'místě' if n == 1 else 'místech'}" if cs else f"put in place without a loss, in {n} {'place' if n == 1 else 'places'}"
        out.append({"text": f"{'dabing' if cs else 'dub'} {name}: {text}", "warn": False})
    caps = ((r.get("made") or {}).get("captions") or {})
    if caps.get("status") in ("added", "joined", "no_subtitles"):
        out += [x for x in made_texts({"captions": caps}, lang)]
    return out


GAP_METHODS = {
    "join": {"cs": "bezztrátově (ticho před původní stopu)", "en": "lossless (silence before the untouched track)"},
    "encode": {"cs": "převod s tichem", "en": "encoded with silence"},
    "keep": {"cs": "originál zůstane, vedle něj AC-3 od nuly", "en": "the original stays, AC-3 from zero next to it"},
    "delay": {"cs": "jen posun", "en": "delay only"},
}
GAP_REASONS = {
    "output_exists": {"cs": "výstupní soubor už existuje", "en": "the output file exists"},
    "no_space": {"cs": "málo místa na disku", "en": "not enough space"},
    "needs_numpy": {"cs": "chybí numpy, bez něj nejde hledat ztracený posun", "en": "numpy is missing, a lost delay cannot be looked for"},
    "track_map_failed": {"cs": "stopy ffprobe a mkvmerge si neodpovídají", "en": "tracks of ffprobe and mkvmerge do not match"},
    "join_differs": {"cs": "spojená stopa se liší od původní", "en": "the joined track differs from the original"},
    "seam": {"cs": "přechod z ticha do filmu se nedekóduje čistě", "en": "the change from silence to the film does not decode cleanly"},
    "encode_failed": {"cs": "převod stopy se nepovedl", "en": "the track could not be encoded"},
    "no_output": {"cs": "mkvmerge nevytvořil soubor", "en": "mkvmerge did not write the file"},
    "check_streams": {"cs": "kontrola: nesedí počet stop", "en": "check: the number of tracks differs"},
    "check_packets": {"cs": "kontrola: ostatní stopy nejsou stejné jako v originálu", "en": "check: the other tracks differ from the original"},
    "read_error_output": {"cs": "kontrola: výsledek nejde přečíst", "en": "check: the result cannot be read"},
    "gap_left": {"cs": "stopa i po opravě začíná pozdě", "en": "a track still begins late"},
    "source_changed": {"cs": "původní soubor se mezitím změnil", "en": "the original changed meanwhile"},
    "tool_failed": {"cs": "nástroj skončil chybou", "en": "a tool failed"},
    "replace_failed": {"cs": "nový soubor nejde uložit na místo filmu, nejspíš ho má otevřený jiný program",
                       "en": "the new file could not take the place of the film, another program probably has it open"},
    "os_error": {"cs": "chyba čtení nebo zápisu", "en": "read or write error"},
}


def gap_method_text(code, lang="cs"):
    return GAP_METHODS.get(code, {}).get(lang) or code


def gap_reason_text(code, lang="cs"):
    return GAP_REASONS.get(code, {}).get(lang) or code


# Subtitles (trackforge_core.subs): roles, how sure they are, the reasons and forced captions of picture tracks
SUBS_ROLE = {
    "cs": {"forced": "forced", "sdh": "pro neslyšící (SDH)", "commentary": "komentář", "full": "plné titulky", "unknown": "nelze určit"},
    "en": {"forced": "forced", "sdh": "for the deaf (SDH)", "commentary": "commentary", "full": "full subtitles", "unknown": "cannot be told"},
}
SUBS_CONFIDENCE = {
    "cs": {"certain": "jistá", "high": "vysoká", "medium": "střední", "label": "podle názvu", "none": "-"},
    "en": {"certain": "certain", "high": "high", "medium": "medium", "label": "by the label", "none": "-"},
}
SUBS_WHY = {
    "cs": {
        "all_flagged": "všech {n} titulků má značku forced",
        "few": "jen {n} titulků ({rate:.1f} za minutu)",
        "other_times": "jen {overlap:.0f} % titulků časově sedí na dialogy plné stopy",
        "sound_cues": "{share:.0f} % titulků obsahuje popisy zvuků / jména mluvčích",
        "more_captions": "stejné časy jako plná stopa a o {more:.0f} % titulků víc",
        "full": "{n} titulků ({rate:.1f} za minutu)",
        "dvd_needs_mkvextract": "DVD titulky jdou rozebrat jen s mkvextract",
        "unreadable": "titulky se nepodařilo přečíst",
        "unknown_format": "tento formát titulků se nerozebírá",
        "_extract": "; obsahuje {n_forced} titulků se značkou forced → lze vytáhnout",
        "unconfirmed_sdh": "označeno jako SDH, obsahem nepotvrzeno; {why}",
        "unconfirmed_commentary": "označeno jako komentář (obsahem titulků to ověřit nejde); {why}",
        "differs": "označeno jako {label}, obsahem spíš {content}; {why}",
    },
    "en": {
        "all_flagged": "all {n} captions have the forced flag",
        "few": "only {n} captions ({rate:.1f} per minute)",
        "other_times": "only {overlap:.0f} % of the captions fit the dialogue of the full track",
        "sound_cues": "{share:.0f} % of the captions describe sounds or name the speaker",
        "more_captions": "the times of the full track and {more:.0f} % more captions",
        "full": "{n} captions ({rate:.1f} per minute)",
        "dvd_needs_mkvextract": "DVD subtitles can be analysed only with mkvextract",
        "unreadable": "the subtitles could not be read",
        "unknown_format": "this format of subtitles is not analysed",
        "_extract": "; {n_forced} captions have the forced flag → they can be taken out",
        "unconfirmed_sdh": "labelled as SDH, the content does not confirm it; {why}",
        "unconfirmed_commentary": "labelled as commentary (the content of subtitles cannot confirm it); {why}",
        "differs": "labelled as {label}, the content is rather {content}; {why}",
    },
}
SUBS_FORCED = {
    "cs": {"unknown": "forced: neověřeno", "none": "forced: žádné", "all": "celá forced ({n_forced})", "some": "forced: {n_forced} z {n} → lze vytáhnout"},
    "en": {"unknown": "forced: not checked", "none": "forced: none", "all": "all forced ({n_forced})", "some": "forced: {n_forced} of {n} → can be taken out"},
}


def subs_role_text(role, lang="cs"):
    return SUBS_ROLE[_lang(lang)].get(role, role)


def subs_confidence_text(code, lang="cs"):
    return SUBS_CONFIDENCE[_lang(lang)].get(code, code)


def subs_forced_text(result, lang="cs"):
    """Does a picture track have forced captions? Empty for text subtitles."""
    return SUBS_FORCED[_lang(lang)].get(result.get("forced") or "", "").format(n=result["n"], n_forced=result["n_forced"])


def subs_reason_text(result, lang="cs"):
    """Why a subtitle track has its role (result of trackforge_core.subs.analyze)."""
    lg = _lang(lang)
    w, t = result["why"], SUBS_WHY[lg]
    out = t.get(w["code"], w["code"]).format(n=result["n"], rate=w.get("rate", 0.0), overlap=w.get("overlap", 0.0) * 100,
                                             share=w.get("share", 0.0) * 100, more=w.get("more", 0.0) * 100)
    if result.get("extractable"):
        out += t["_extract"].format(n_forced=result["n_forced"])
    if result.get("note"):
        out = t[result["note"]].format(why=out, label=subs_role_text(result["label"], lg), content=subs_role_text(result.get("content"), lg))
    return out


# Changes of the subtitles (trackforge_core.subs_fix): why the film stayed as it was
SUBS_FIX = {
    "cs": {"probe_failed": "soubor nejde přečíst", "track_map_failed": "seznam titulků z ffprobe a mkvmerge nesouhlasí",
           "no_text": "v titulcích se nepodařilo nic přečíst", "mux_failed": "chyba mkvmerge ({detail})", "check_streams": "nový soubor má jiné stopy, než má mít ({detail})",
           "replace_failed": "nový soubor nejde uložit na místo filmu, nejspíš ho má otevřený jiný program; film zůstal beze změny ({detail})"},
    "en": {"probe_failed": "the file cannot be read", "track_map_failed": "the subtitles listed by ffprobe and mkvmerge do not agree",
           "no_text": "nothing could be read in the subtitles", "mux_failed": "mkvmerge error ({detail})", "check_streams": "the new file has other tracks than it should have ({detail})",
           "replace_failed": "the new file could not take the place of the film, another program probably has it open; the film was left as it was ({detail})"},
}


def subs_fix_text(reason, detail="", lang="cs"):
    return SUBS_FIX[_lang(lang)].get(reason, reason or "").format(detail=detail)


def check_problem_text(code, lang="cs"):
    """clean.Checked.problem as a sentence."""
    return CHECK_PROBLEMS.get(code, {}).get(_lang(lang), code)


HEALTH_PROBLEMS = {
    "missing": {"cs": "soubor chybí nebo je prázdný", "en": "the file is missing or empty"},
    "incomplete": {"cs": "soubor není celý, nejspíš se nedokopíroval nebo nestáhl", "en": "the file is not whole, most likely it was not copied or downloaded to its end"},
    "duration": {"cs": "nejde zjistit délka filmu, hlavička je nejspíš poškozená", "en": "the length of the film cannot be read, its header is most likely damaged"},
    "no_video": {"cs": "v souboru není obraz", "en": "there is no picture in the file"},
    "no_audio": {"cs": "v souboru není zvuk", "en": "there is no sound in the file"},
    "unreadable": {"cs": "soubor se nepodařilo přečíst celý", "en": "the file could not be read to its end"},
}


def health_texts(h, lang="cs"):
    """health.Health (to_dict) in sentences: [{"text", "level": bad | warn | info, "at": seconds or None}], the worst first. [] = nothing was found."""
    h, lang, out = h or {}, _lang(lang), []
    cs = lang == "cs"

    def add(level, text, at=None):
        out.append({"text": text, "level": level, "at": at})

    def track(x):
        codec = {"ac3": "AC-3", "eac3": "E-AC-3", "dts": "DTS", "truehd": "TrueHD", "flac": "FLAC", "aac": "AAC"}.get(x.get("codec"), (x.get("codec") or "").upper())
        return " ".join(p for p in (f"[{x['idx']}]" if x.get("idx") is not None else "", x.get("lang") or "", codec) if p)
    problem = h.get("problem")
    if problem == "holes":
        for x in h["holes"]:
            t = length_text(x["b"] - x["a"], lang)
            add("bad", f"chybí kus filmu: {t} v {clock(x['a'])}" if cs else f"a piece of the film is missing: {t} at {clock(x['a'])}", x["a"])
    elif problem == "ends_early":
        add("bad", f"film končí v {clock(h['ends'])}, podle hlavičky má mít {clock(h['duration'])}" if cs else f"the film ends at {clock(h['ends'])}, by its header it should have {clock(h['duration'])}", max(0.0, h["ends"] - 10))
    elif problem:
        add("bad", HEALTH_PROBLEMS.get(problem, {}).get(lang, problem) + (f" ({h['detail']})" if problem == "unreadable" and h.get("detail") else ""))
    if h.get("short"):
        add("bad", f"na konci chybí {size_text(h['short'], lang)} z {size_text(h['size'], lang)}" if cs else f"{size_text(h['short'], lang)} of {size_text(h['size'], lang)} are missing at the end")
    by = {}
    for x in h.get("errors") or []:
        by.setdefault((x["what"], track(x)), []).append(x)
    for (what, name), rows in by.items():
        long = next((x for x in rows if h.get("duration") and x["to"] - x["t"] > 0.8 * h["duration"]), None)
        places = ", ".join(clock(x["t"]) for x in rows)
        if what == "sound" and long:
            add("warn", f"zvuk {name}: kontrolní součty nesedí po celé délce, nejspíš chyba výroby a ne souboru" if cs else
                f"sound {name}: the checksums are wrong all the way, most likely since it was made and not a damage of the file", long["t"])
        elif what == "sound":
            add("warn", f"zvuk {name}: {'vadné místo' if len(rows) == 1 else 'vadná místa'} v {places}" if cs else f"sound {name}: broken at {places}", rows[0]["t"])
        elif what == "picture":
            add("warn", f"obraz: {'vadné místo' if len(rows) == 1 else 'vadná místa'} v {places}" if cs else f"picture: broken at {places}", rows[0]["t"])
        elif problem not in ("ends_early", "unreadable"):
            add("warn", f"chyba v zápisu souboru kolem {places}, z filmu ale nic nechybí" if cs else f"an error in the structure of the file around {places}, but nothing of the film is missing", rows[0]["t"])
    if h.get("more_errors"):
        add("warn", f"a dalších vadných míst: {h['more_errors']}" if cs else f"and more broken places: {h['more_errors']}")
    for x in h.get("thin") or []:
        t = length_text(x["s"], lang)
        add("warn", f"ve stopě {track(x)} chybí {t} zvuku; kde, řekne přečtení celého filmu" if cs else f"track {track(x)} lacks {t} of sound; reading the whole film says where")
    for x in h.get("track_holes") or []:
        t = length_text(x["b"] - x["a"], lang)
        if x.get("end"):
            add("warn", f"stopa {track(x)} končí v {clock(x['a'])}, o {t} dřív než film" if cs else f"track {track(x)} ends at {clock(x['a'])}, {t} before the film", max(0.0, x["a"] - 10))
            continue
        add("warn", f"stopa {track(x)} nemá v {clock(x['a'])} žádný zvuk ({t})" if cs else f"track {track(x)} has no sound at {clock(x['a'])} ({t})", x["a"])
    if h.get("pictures"):
        add("warn", "obal je uložený jako video, odebere ho Úklid MKV" if cs else "a cover is stored as video, Cleaning takes it away")
    for x in h.get("early") or []:
        t = length_text(x["s"], lang)
        add("info", f"stopa {track(x)} končí v {clock(x['a'])}, o {t} dřív než film (nejspíš jen závěrečné titulky)" if cs else
            f"track {track(x)} ends at {clock(x['a'])}, {t} before the film (most likely only the closing titles)", max(0.0, x["a"] - 10))
    for x in h.get("late") or []:
        t = length_text(x["ms"] / 1000, lang)
        add("info", f"zvuk [{x['idx']}] {x['lang']} začíná až po {t}, doplní ho Začátek zvuku" if cs else f"sound [{x['idx']}] {x['lang']} begins only after {t}, Start of the sound fills it")
    return out


def finish_texts(done, lang="cs"):
    """What the steps of finish.run and upkeep.run really changed, one sentence each: [{"text", "warn"}]."""
    lang, out = _lang(lang), []
    cs = lang == "cs"

    def add(text, warn=False):
        out.append({"text": text, "warn": warn})
    for d in done or []:
        k, st = d.get("step"), d.get("status")
        for a in d.get("unread", []):                          # said also when nothing was added
            add(f"titulky {a['lang']} se přečíst nepodařilo" if cs else f"the {a['lang']} subtitles could not be read", True)
        if st == "failed":
            name = FINISH_STEPS.get(k, {}).get(lang, k)
            add((f"{name}: nepovedlo se" if cs else f"{name}: failed") + (f" ({d['reason']})" if d.get("reason") else ""), True)
        elif st != "changed":
            continue
        elif k == "drop":
            add((f"odebrané zvukové stopy: {len(d['tracks'])}" if cs else f"audio tracks removed: {len(d['tracks'])}"))
        elif k == "fallback":
            for a in d.get("added", []):
                codec = {"ac3": "AC-3", "eac3": "E-AC-3"}.get(a["codec"], a["codec"])
                add(f"{'přidaná záložní stopa' if cs else 'fallback track added'}: {a['lang']} {codec} {a['rate'].rstrip('k')} kb/s")
        elif k == "forced":
            which = f" ({', '.join(d['langs'])})" if d.get("langs") else ""
            add(("vynucené titulky mají vlastní stopu" if cs else "forced captions have a track of their own") + which)
        elif k == "mark":
            add(f"opravené označení stop: {d.get('marked', 0)}" if cs else f"labels corrected: {d.get('marked', 0)}")
        elif k == "text":
            for a in d.get("added", []):
                kind = (("vynucené " if cs else "forced ") if a["forced"] else "")
                add(f"{kind}titulky přečtené do textu: {a['lang']}, {a['count']}×" if cs else f"{kind}subtitles read as text: {a['lang']}, {a['count']}×")
                if a.get("doubt"):
                    add(f"nejisté titulky, na které se vyplatí podívat ({a['lang']}): {a['doubt']}" if cs else f"uncertain captions worth a look ({a['lang']}): {a['doubt']}", True)
        elif k == "ass":
            n, spare = d.get("added", 0), d.get("removed", 0) - d.get("added", 0)
            if n or spare <= 0:
                add(f"titulky ASS převedené na SRT: {n}" if cs else f"ASS subtitles converted to SRT: {n}")
            if spare > 0:
                add(f"odebrané titulky ASS, které film má i jako SRT, nebo jsou prázdné: {spare}" if cs else f"ASS subtitles removed, because the film has them as SRT or they are empty: {spare}")
        elif k in ("empty", "dedup"):
            name = {"empty": ("odebrané prázdné titulky", "empty subtitles removed"), "dedup": ("odebrané titulky uložené dvakrát", "duplicate subtitles removed")}[k][0 if cs else 1]
            add(f"{name}: {d.get('removed', 0)}")
        elif k == "clean":
            bits = [("název" if cs else "title") if d.get("title") else "", ("tagy" if cs else "tags") if d.get("tags") else "", ("přílohy" if cs else "attachments") if d.get("attachments") else "",
                    ("obal uložený jako video" if cs else "cover stored as video") if d.get("pictures") else "", ("výchozí stopy" if cs else "default flags") if d.get("defaults") else ""]
            bits = ", ".join(b for b in bits if b)
            add(("uklizená hlavička" if cs else "header cleaned") + (f": {bits}" if bits else ""))
        elif k == "style":
            bits = [("pořadí" if cs else "order") if d.get("reordered") else "", (f"názvy ({d['names']})" if cs else f"names ({d['names']})") if d.get("names") else "",
                    (f"výchozí stopy ({d['defaults']})" if cs else f"default flags ({d['defaults']})") if d.get("defaults") else ""]
            add(("stopy podle Nastavení: " if cs else "tracks by Settings: ") + ", ".join(b for b in bits if b))
    return out


def _composed_texts(x, lang):
    """One track of the dub that was put together (assemble.audio): [{"text", "warn"}]"""
    cs, name = lang == "cs", f"[{x['track']}] {x['lang']}"
    what = []
    if x["parts"] > 1:
        what.append(f"složený {'ze' if x['parts'] in (2, 3, 4) else 'z'} {x['parts']} částí" if cs else f"put together from {x['parts']} parts")
    if x.get("pitch"):
        what.append(({"resample": "zpomalený i s výškou zvuku", "atempo": "zpomalený, výška zvuku zůstala"} if cs else
                     {"resample": "slowed down together with the pitch", "atempo": "slowed down, the pitch stayed"})[x["pitch"]])
    if x.get("filled", 0) >= 0.1:
        t = length_text(x["filled"], lang)
        what.append(f"{t} doplněno z originálu" + (f" (hlasitost {x['gain']:+.1f} dB)".replace(".", ",").replace("-", "−") if abs(x.get("gain") or 0) >= 1 else "") if cs
                    else f"{t} filled from the original" + (f" (volume {x['gain']:+.1f} dB)" if abs(x.get("gain") or 0) >= 1 else ""))
    if x.get("left_out", 0) >= 0.5:
        t = length_text(x["left_out"], lang)
        what.append(f"{t} vynecháno" if cs else f"{t} left out")
    what.append(("bez ztráty kvality" if x["lossless"] else "nově zakódovaný do AC-3 640 kb/s") if cs else ("without a loss" if x["lossless"] else "encoded as AC-3 640 kb/s"))
    out = [{"text": (f"dabing {name}: " if cs else f"dub {name}: ") + ", ".join(what), "warn": False}]
    if x.get("pitch") and not x.get("pitch_sure", True):
        out.append({"text": f"dabing {name}: výšku zvuku nešlo změřit, poslechněte si ji" if cs else f"dub {name}: the pitch could not be measured, please listen to it", "warn": True})
    return out


def made_texts(r, lang="cs"):
    """The result of dub.make as sentences: [{"text", "warn"}]."""
    lang, out = _lang(lang), []
    cs = lang == "cs"
    made = r.get("made") or []
    if r.get("sync") and not any(x["parts"] > 1 for x in made):
        ms = f"{r['delay_ms']:+,d}".replace(",", " ").replace("-", "−")
        tempo = (f", tempo ×{r['tempo']:.6f}") if r.get("stretched") else ""
        out.append({"text": (f"dabing posunutý o {ms} ms" if cs else f"dub moved by {ms} ms") + tempo, "warn": False})
    for x in made:
        out += _composed_texts(x, lang)
    caps = r.get("captions") or {}
    if caps.get("status") in ("added", "joined"):
        out.append({"text": f"k místům v původním znění přidané vynucené titulky ({caps['lang']}, {caps['captions']}×)" if cs
                    else f"forced captions added for the places in the original language ({caps['lang']}, {caps['captions']}×)", "warn": False})
    elif caps.get("status") == "no_subtitles":
        out.append({"text": f"místa v původním znění zůstala bez titulků, ve filmu nejsou úplné titulky ({caps['lang']})" if cs
                    else f"the places in the original language have no captions, the film has no full subtitles ({caps['lang']})", "warn": True})
    done = r.get("checked") or {}
    if done.get("places"):
        ms = f"{done['worst_ms']:.0f}"
        out.append({"text": f"hotový film změřený na {done['places']} místech, dabing sedí na {ms} ms" if cs
                    else f"the finished film measured in {done['places']} places, the dub fits within {ms} ms", "warn": False})
    if r.get("trimmed"):
        out.append({"text": f"zvuk zkrácený na délku obrazu, konec o {r['trimmed']} s" if cs else f"sound cut at the end of the picture, by {r['trimmed']} s", "warn": False})
    elif r.get("over", 0) > 1:
        out.append({"text": f"dabing je o {r['over']} s delší než obraz" if cs else f"the dub is {r['over']} s longer than the picture", "warn": True})
    for x in r.get("left") or []:
        out.append({"text": f"stopa {x} se nedala použít" if cs else f"track {x} could not be used", "warn": True})
    f = r.get("finish") or {}
    out += finish_texts(f.get("done"), lang)
    for w in f.get("warnings") or []:
        if w["code"] == "late":
            out.append({"text": f"stopa [{w['idx']}] {w['lang']} začíná až po {w['ms'] / 1000:.1f} s" if cs else f"track [{w['idx']}] {w['lang']} begins after {w['ms'] / 1000:.1f} s", "warn": True})
        elif w["code"] == "duration":
            out.append({"text": f"délka se od původního filmu liší o {w['seconds']} s" if cs else f"the duration differs from the film by {w['seconds']} s", "warn": True})
        elif w["code"] == "tags_unreadable":
            out.append({"text": "údaje kvalitního filmu nešly přečíst" if cs else "the tags of the good film could not be read", "warn": True})
        elif w["code"] == "picture_track":
            out.append({"text": "ve filmu je obal uložený jako video" if cs else "the film has a cover stored as video", "warn": True})
    return out
