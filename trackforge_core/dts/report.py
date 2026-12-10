"""DTS cores – report of the analysis (dts_report.md / .csv / .json, Czech)."""
import csv
import json
import os


def fmt_bytes(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}".replace(".", ",")
        n /= 1000.0


def write_report(rep, out_dir, roots=(), lang="cs"):
    """dts_report.md, dts_report.csv, dts_report.json into out_dir. Returns the paths."""
    os.makedirs(out_dir, exist_ok=True)
    tot = rep["totals"]
    files = rep["files"]
    p_json = os.path.join(out_dir, "dts_report.json")
    with open(p_json, "w", encoding="utf-8") as fh:
        json.dump({"totals": tot, "seconds": rep.get("seconds"), "roots": list(roots),
                   "files": [f.to_dict() for f in files if f.pairs or f.error or f.truehd_ac3]}, fh, ensure_ascii=False, indent=1)
    p_csv = os.path.join(out_dir, "dts_report.csv")
    with open(p_csv, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["soubor", "velikost_B", "dvojice", "dts_hd", "jadro", "jazyk", "kanaly_hd", "kanaly_jadro", "uspora_B",
                    "odhad", "ramce_hd", "ramce_jadro", "ramce_sedi"])
        for f in files:
            for p in f.pairs:
                w.writerow([f.path, f.size, len(f.pairs), p.hd.idx, p.core.idx, p.core.lang, p.hd.channels, p.core.channels,
                            p.saving, "ano" if p.saving_estimated else "", p.hd.frames if p.hd.frames is not None else "",
                            p.core.frames if p.core.frames is not None else "",
                            "" if p.frames_equal is None else ("ano" if p.frames_equal else "ne")])
    p_md = os.path.join(out_dir, "dts_report.md")
    pct_files = (100.0 * tot["saving"] / tot["bytes_with_pairs"]) if tot["bytes_with_pairs"] else 0.0
    pct_all = (100.0 * tot["saving"] / tot["bytes"]) if tot["bytes"] else 0.0
    lines = [
        "# Jádra DTS – analýza",
        "",
        f"- Prohledáno: **{tot['files']}** souborů, {fmt_bytes(tot['bytes'])}" + (f" (chyby čtení: {tot['errors']})" if tot["errors"] else ""),
        f"- Se samostatným jádrem DTS: **{tot['files_with_pairs']}** souborů ({tot['pairs']} dvojic), {fmt_bytes(tot['bytes_with_pairs'])}",
        f"- Uvolní se: **{fmt_bytes(tot['saving'])}** ({pct_files:.1f} % jejich velikosti, {pct_all:.1f} % všeho prohledaného)".replace(".", ","),
        f"- Počet rámců jádra a DTS-HD nesedí: {tot['frames_mismatch_pairs']} dvojic, neznámý (bez statistik): {tot['frames_unknown_pairs']}",
        f"- Odhad z datového toku (bez statistik mkvmerge): {tot['saving_estimated_files']} souborů",
        f"- Jen pro přehled – TrueHD + AC3 stejného jazyka (sloučit nejde): {tot['truehd_ac3_files']} souborů, AC3 {fmt_bytes(tot['truehd_ac3_bytes'])}",
        f"- Doba analýzy: {rep.get('seconds', 0):.0f} s",
        "",
        "## Podle složek",
        "",
        "| Složka | Souborů | Velikost | Úspora |",
        "|---|---:|---:|---:|",
    ]
    for g, v in list(tot.get("groups", {}).items())[:60]:
        lines.append(f"| {g} | {v['files']} | {fmt_bytes(v['bytes'])} | {fmt_bytes(v['saving'])} |")
    lines += ["", "## Soubory (od největší úspory)", "", "| Soubor | Velikost | Dvojice | Úspora | Rámce |", "|---|---:|---|---:|---|"]
    for f in sorted([f for f in files if f.pairs], key=lambda f: -f.saving):
        desc = ", ".join(f"[{p.hd.idx}] {p.hd.profile} {p.hd.channels}ch ← [{p.core.idx}] {p.core.lang}" for p in f.pairs)
        fr = ", ".join("?" if p.frames_equal is None else ("sedí" if p.frames_equal else f"{p.frames_diff:+d}") for p in f.pairs)
        lines.append(f"| {f.path} | {fmt_bytes(f.size)} | {desc} | {fmt_bytes(f.saving)}{' (odhad)' if any(p.saving_estimated for p in f.pairs) else ''} | {fr} |")
    errs = [f for f in files if f.error]
    if errs:
        lines += ["", "## Chyby čtení", ""] + [f"- {f.path}: {f.error}" for f in errs]
    with open(p_md, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return {"md": p_md, "csv": p_csv, "json": p_json}
