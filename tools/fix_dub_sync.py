"""TrackForge – oprava synchronizace dabingu v hotových MKV souborech.

Vždy vytvoří OPRAVENOU KOPII do zvláštní složky. Původní soubor se nikdy nemění.
Po opravě kopii znovu změří (check_dub_sync.py) a vypíše, jestli už sedí.

Typy oprav:
  - stálý posun     -> bezztrátově (mkvmerge --sync), stopa se nepřevádí
  - rozjíždění      -> stopa se nepatrně přepočítá (převzorkování) a znovu zakóduje stejným kodekem
  - odebrání stopy  -> bezztrátově

Použití:
  1) podle reportu z check_dub_sync.py (jen vybrané filmy):
     python fix_dub_sync.py --report D:\\TrackForge\\reports\\dub_sync_report.json --only "Film A" "Film B"
  2) ručně:
     python fix_dub_sync.py --file "D:\\Filmy\\Film (2000).mkv" --offset 3=-170
     python fix_dub_sync.py --file "D:\\Filmy\\Film (2000).mkv" --drop 4 --offset 3=-170
     python fix_dub_sync.py --file "..." --keep-one-cz

  --offset IDX=MS  : změřený posun stopy IDX (index z reportu, např. [3]) v ms; oprava ho odečte
  --drift IDX=A,B  : rozjíždění: posun A ms na začátku filmu a B ppm (z reportu)
  --out-dir        : kam uložit kopie (výchozí: podsložka "_TrackForge_opraveno" vedle filmu)

Tagy kopie (viz docs/tags.md): globální tagy originálu (ENCODING_* …) zůstanou. Po opravě posunu se zapíše
AUDIO_SYNC_CHECK = verified (kontrola kopie potvrdila, že všechny CZ stopy sedí) nebo manual (ruční oprava
bez kontroly, --file s --no-verify) a AUDIO_SYNC_DATE. Když kontrola nic nepotvrdí, dřívější AUDIO_SYNC_* zmizí.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_dub_sync as chk  # noqa: E402
import mkv_tags as mtags  # noqa: E402

CREATE_NO_WINDOW = chk.CREATE_NO_WINDOW
CONF_RANK = {"nízká": 0, "střední": 1, "vysoká": 2}


def mkv_info(mkvmerge, path):
    r = subprocess.run([mkvmerge, "-J", path], capture_output=True, text=True, encoding="utf-8", errors="ignore",
                       creationflags=CREATE_NO_WINDOW)
    return json.loads(r.stdout)


def audio_idx_to_mkv_id(info_probe, info_mkv):
    ff = [s["index"] for s in info_probe.get("streams", []) if s.get("codec_type") == "audio"]
    mk = [t["id"] for t in info_mkv.get("tracks", []) if t.get("type") == "audio"]
    if len(ff) != len(mk):
        raise RuntimeError("Nesouhlasí počet zvukových stop ffprobe / mkvmerge, soubor přeskakuji.")
    return dict(zip(ff, mk))


def encoder_for(track):
    """Stejný kodek a datový tok jako původní stopa, kde to jde."""
    c, ch, br = track["codec"], track["channels"], track.get("bit_rate") or 0
    if c in ("ac3", "eac3", "aac"):
        default = {"ac3": 448000 if ch > 2 else 192000, "eac3": 640000 if ch > 2 else 224000, "aac": 384000 if ch > 2 else 192000}[c]
        ext = {"ac3": ".ac3", "eac3": ".eac3", "aac": ".m4a"}[c]
        return ["-c:a", c, "-b:a", str(br or default)], ext, c
    if c in ("flac",) or c.startswith("pcm"):
        return ["-c:a", "flac"], ".flac", "flac"
    # DTS, TrueHD a další: FFmpeg je neumí kvalitně zakódovat -> E-AC3
    if ch > 6:
        return ["-c:a", "eac3", "-b:a", "1024000"], ".eac3", "eac3"
    return ["-c:a", "eac3", "-b:a", "640000" if ch > 2 else "256000"], ".eac3", "eac3"


def run(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore", creationflags=CREATE_NO_WINDOW)
    exe = os.path.basename(cmd[0]).lower()
    ok = r.returncode == 0 or (exe.startswith("mkv") and r.returncode == 1)
    if not ok:
        raise RuntimeError(f"{what} selhalo: {(r.stderr or r.stdout).strip()[-400:]}")


def tool_near(mkvmerge, name):
    """mkvextract / mkvpropedit ze stejné složky jako mkvmerge, jinak z PATH."""
    d = os.path.dirname(mkvmerge) if mkvmerge and os.path.dirname(mkvmerge) else ""
    for c in ((os.path.join(d, name + ".exe"), os.path.join(d, name)) if d else ()):
        if os.path.exists(c):
            return c
    return shutil.which(name)


def update_sync_tags(out_path, status, mkvmerge):
    """Stav synchronizace dabingu do globálních tagů kopie; ostatní globální tagy (ENCODING_* …) zůstanou."""
    mkvextract, mkvpropedit = tool_near(mkvmerge, "mkvextract"), tool_near(mkvmerge, "mkvpropedit")
    cur = mtags.mkvtags_read(mkvextract, out_path, CREATE_NO_WINDOW)
    if cur is None or not mkvpropedit:
        print("   ⚠️ tagy synchronizace nezapsány (chybí mkvextract nebo mkvpropedit)")
        return
    prefix, vals = mtags.mkvtags_sync_values("AUDIO", status)
    glob = mtags.mkvtags_set(mtags.mkvtags_global(cur, None), prefix, vals)
    if mtags.mkvtags_write_global(mkvpropedit, out_path, glob, CREATE_NO_WINDOW):
        print(f"   tagy: AUDIO_SYNC_CHECK={status}" if status else "   tagy: výsledek nepotvrzen, dřívější AUDIO_SYNC_* odstraněny")
    else:
        print("   ⚠️ zápis tagů selhal (mkvpropedit)")


def fix_file(path, offsets, drifts, drops, keep_one_cz, out_dir, tools, verify=True, manual=False):
    ffmpeg, ffprobe, mkvmerge = tools
    if not out_dir:
        out_dir = os.path.join(os.path.dirname(os.path.abspath(path)), "_TrackForge_opraveno")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, os.path.basename(path))
    if os.path.abspath(out_path) == os.path.abspath(path):
        raise RuntimeError("Výstup by přepsal originál, zvolte jinou --out-dir.")

    print(f"\n=== {os.path.basename(path)}")
    pinfo = chk.probe(ffprobe, path)
    if not pinfo:
        raise RuntimeError("ffprobe soubor nepřečetl")
    tracks = {t["idx"]: t for t in chk.audio_tracks(pinfo)}
    minfo = mkv_info(mkvmerge, path)
    to_mkv = audio_idx_to_mkv_id(pinfo, minfo)

    drops = set(drops)
    if keep_one_cz:
        cz = [t for t in tracks.values() if t["lang"] in chk.CZ_CODES and not t["skip"] and t["idx"] not in drops]
        if len(cz) > 1:
            keep = sorted(cz, key=lambda t: (-t["channels"], -(t.get("bit_rate") or 0), t["idx"]))[0]
            for t in cz:
                if t["idx"] != keep["idx"]:
                    drops.add(t["idx"])
            print(f"   ponechávám jednu CZ stopu: {chk.track_label(keep)}; odebírám: {sorted(d for d in drops if d in tracks)}")
    for d in drops:
        if d not in tracks:
            raise RuntimeError(f"Stopa {d} není zvuková stopa tohoto souboru.")
    offsets = {k: v for k, v in offsets.items() if k not in drops}
    drifts = {k: v for k, v in drifts.items() if k not in drops}
    for k in list(offsets) + list(drifts):
        if k not in tracks:
            raise RuntimeError(f"Stopa {k} není zvuková stopa tohoto souboru.")

    with tempfile.TemporaryDirectory(dir=out_dir) as tmp:
        new_inputs = []  # (mkv_id_původní, soubor, track, delay_ms)
        for idx, (a_ms, b_ppm) in drifts.items():
            t = tracks[idx]
            b = b_ppm * 1e-6
            enc, ext, codec = encoder_for(t)
            new_file = os.path.join(tmp, f"fixed_{idx}{ext}")
            sr = t["sample_rate"]
            af = f"aresample=async=1:first_pts=0,asetrate={sr * (1.0 + b):.6f},aresample={sr}"
            print(f"   stopa [{idx}]: přepočet rozjíždění {b_ppm:+.1f} ppm, kodek {t['codec']} -> {codec}…")
            # -copyts: bez něj FFmpeg odečte začátek souboru a stopa ze souboru, který nezačíná v nule, by se posunula
            run([ffmpeg, "-v", "error", "-y", "-copyts", "-i", path, "-map", f"0:{idx}", "-af", af, *enc, new_file], "Převod stopy")
            new_inputs.append((to_mkv[idx], new_file, t, round(-a_ms / (1.0 + b))))

        cmd = [mkvmerge, "-o", out_path]
        removed = [to_mkv[i] for i in drops] + [m for m, _, _, _ in new_inputs]
        if removed:
            cmd += ["--audio-tracks", "!" + ",".join(str(i) for i in sorted(set(removed)))]
        for idx, off in offsets.items():
            cmd += ["--sync", f"{to_mkv[idx]}:{-int(round(off))}"]
            print(f"   stopa [{idx}]: posun {-int(round(off)):+d} ms (bezztrátově)")
        cmd.append(path)

        replace_map = {}
        for k, (mkv_id, f, t, delay) in enumerate(new_inputs, 1):
            props = next(x for x in minfo["tracks"] if x["id"] == mkv_id).get("properties", {})
            cmd += ["--language", f"0:{props.get('language', 'cze')}", "--sync", f"0:{delay}",
                    "--default-track", f"0:{'yes' if props.get('default_track') else 'no'}"]
            if props.get("track_name"):
                cmd += ["--track-name", f"0:{props['track_name']}"]
            cmd.append(f)
            replace_map[mkv_id] = k
            print(f"   stopa [{t['idx']}]: posun {delay:+d} ms")

        order = []
        for tr in minfo["tracks"]:
            if tr["id"] in replace_map:
                order.append(f"{replace_map[tr['id']]}:0")
            elif tr["type"] == "audio" and tr["id"] in [to_mkv[i] for i in drops]:
                continue
            else:
                order.append(f"0:{tr['id']}")
        cmd += ["--track-order", ",".join(order)]
        run(cmd, "Skládání (mkvmerge)")

    print(f"   uloženo: {out_path}")
    if verify:
        res = chk.check_file(out_path, ffmpeg, ffprobe, chk.POINTS)
        # Doladění: zbytkový stálý posun (např. zpoždění kodéru po převodu) se srovná bezztrátově
        fine = {tr["cz"]["idx"]: tr["model"]["offset_ms"] for tr in res.get("tracks", [])
                if tr.get("model", {}).get("type") == "offset" and 15 <= abs(tr["model"]["offset_ms"]) <= 300
                and tr.get("confidence") in ("střední", "vysoká")}
        if fine:
            p2, m2 = chk.probe(ffprobe, out_path), mkv_info(mkvmerge, out_path)
            ids = audio_idx_to_mkv_id(p2, m2)
            tmp_out = out_path + ".tmp.mkv"
            cmd = [mkvmerge, "-o", tmp_out]
            for idx, off in fine.items():
                cmd += ["--sync", f"{ids[idx]}:{-int(off)}"]
                print(f"   doladění stopy [{idx}]: {-int(off):+d} ms (bezztrátově)")
            run(cmd + [out_path], "Doladění (mkvmerge)")
            os.replace(tmp_out, out_path)
            res = chk.check_file(out_path, ffmpeg, ffprobe, chk.POINTS)
        for tr in res.get("tracks", []):
            print(f"   kontrola: {chk.track_label(tr['cz'])}: {tr['verdict']}: {tr['detail']}")
        if not res.get("tracks"):
            print(f"   kontrola: {res['status']}: {res.get('detail', '')}")
    # Tagy: jen když se měnila synchronizace (odebrání stop na ni vliv nemá)
    if offsets or drifts:
        status = None
        if verify:
            cz = res.get("tracks", [])
            if cz and all(tr.get("verdict") == "SEDÍ" for tr in cz):
                status = mtags.MKVTAGS_SYNC_VERIFIED
        elif manual:
            status = mtags.MKVTAGS_SYNC_MANUAL
        update_sync_tags(out_path, status, mkvmerge)
    return out_path


def parse_pairs(items, kind):
    out = {}
    for it in items or []:
        k, v = it.split("=", 1)
        if kind == "offset":
            out[int(k)] = float(v)
        else:
            a, b = v.split(",")
            out[int(k)] = (float(a), float(b))
    return out


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Oprava synchronizace dabingu (vždy do kopie).")
    ap.add_argument("--report", help="dub_sync_report.json z check_dub_sync.py")
    ap.add_argument("--only", nargs="+", help="jen filmy, jejichž název obsahuje některý z textů")
    ap.add_argument("--min-confidence", default="střední", choices=list(CONF_RANK), help="z reportu brát jen opravy s touto jistotou a vyšší")
    ap.add_argument("--file", help="ruční oprava jednoho souboru")
    ap.add_argument("--offset", nargs="+", help="IDX=MS, změřený posun stopy (kladný = dabing je pozdě)")
    ap.add_argument("--drift", nargs="+", help="IDX=A_MS,B_PPM, rozjíždění z reportu")
    ap.add_argument("--drop", nargs="+", type=int, default=[], help="indexy zvukových stop k odebrání")
    ap.add_argument("--keep-one-cz", action="store_true", help="ponechat jen jednu (nejlepší) CZ stopu")
    ap.add_argument("--out-dir")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--ffmpeg")
    ap.add_argument("--ffprobe")
    ap.add_argument("--mkvmerge")
    args = ap.parse_args()

    tools = (chk.find_tool("ffmpeg", args.ffmpeg), chk.find_tool("ffprobe", args.ffprobe), chk.find_tool("mkvmerge", args.mkvmerge))

    jobs = []
    if args.file:
        jobs.append((args.file, parse_pairs(args.offset, "offset"), parse_pairs(args.drift, "drift"), args.drop, args.keep_one_cz, True))
    if args.report:
        with open(args.report, encoding="utf-8") as f:
            rep = json.load(f)
        for r in rep["results"]:
            name = os.path.basename(r["file"])
            if args.only and not any(s.lower() in name.lower() for s in args.only):
                continue
            offs, drs = {}, {}
            for tr in r.get("tracks", []):
                if tr.get("verdict") != "K OPRAVĚ" or CONF_RANK.get(tr.get("confidence"), -1) < CONF_RANK[args.min_confidence]:
                    continue
                m = tr["model"]
                if m["type"] == "segments":
                    print(f"- {name} [{tr['cz']['idx']}]: posun se mění po částech, automaticky zatím neopravuji (lepší jiný zdroj dabingu)")
                    continue
                if m["type"] == "offset":
                    offs[tr["cz"]["idx"]] = m["offset_ms"]
                else:
                    drs[tr["cz"]["idx"]] = (m["a_ms"], m["b_ppm"])
            if offs or drs or args.keep_one_cz or args.drop:
                jobs.append((r["file"], offs, drs, args.drop, args.keep_one_cz, False))
            else:
                print(f"- {name}: nic k opravě s jistotou '{args.min_confidence}' nebo vyšší")

    if not jobs:
        sys.exit("Nic k opravě. Zadejte --file nebo --report.")
    done, failed = 0, 0
    for path, offs, drs, drops, keep, manual in jobs:
        try:
            fix_file(path, offs, drs, drops, keep, args.out_dir, tools, verify=not args.no_verify, manual=manual)
            done += 1
        except Exception as e:
            failed += 1
            print(f"   ❌ {e}")
    print(f"\nHotovo: opraveno {done}, chyb {failed}. Originály zůstaly beze změny.")


if __name__ == "__main__":
    main()
