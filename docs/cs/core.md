# Jádro TrackForge (`trackforge_core`)

[← README](../../README.cs.md) · [English](../core.md)

Výpočetní část TrackForge jako balík v Pythonu bez okna. Stejný kód používá desktopová aplikace, příkazová řádka
i [HB Cluster](https://github.com/maseklab/hb-cluster), takže se jejich výsledky nemohou rozejít.

- **Bez okna a bez nastavení:** jádro nečte nastavení žádné aplikace. Cesty k nástrojům a volby dostává (`Ctx`, `Tools`).
- **Jen numpy.** Vzájemná korelace a převzorkování jsou napsané v numpy (desktopová aplikace dřív používala SciPy;
  výsledky se shodují až na zaokrouhlení desetinných čísel).
- **Jen relativní importy:** balík funguje i jako kopie pod jiným názvem.
- **Verze uvnitř:** `trackforge_core.__version__` (stejná jako aplikace), verze formátu JSON `trackforge_core.SCHEMA`.

## Příkazová řádka

```
python -m trackforge_core [volby] <příkaz> ...

  probe SOUBOR...                       stopy souborů tak, jak je čte desktopová aplikace
  roles CESTA... [--no-audio]           komentáře a zvukový popis mezi zvukovými stopami
  solve DOBRÝ DABING [--points 5|10|15|25] [--mode classic|envelope|optical]
                                        tempo a posun dabingu + ověření po celé délce filmu
  verify DOBRÝ DABING --tempo T --delay D [--mode classic|envelope]
                                        ověření zadaného tempa a posunu
  dts scan CESTA... [--report SLOŽKA] [--all]   jádra DTS: kolik souborů, jak velké, kolik místa se ušetří
  dts verify CESTA...                   jádra DTS: úplný důkaz (čte celé soubory)
  dts merge CESTA... [--in-place] [--suffix .dts_slouceno]
                                        jádra DTS: odebrat samostatné jádro po důkazu a kontrole

solve / verify:  --ref-good IDX --ref-bad IDX   referenční stopy (index ffprobe), jinak se vyberou samy
roles / dts:     --no-recursive                 jinak se ve složkách hledají .mkv i v podsložkách
Volby:           --ffmpeg --ffprobe --mkvmerge --mkvextract --mkvpropedit   cesty k nástrojům (jinak PATH)
                 --lang cs|en (textová pole), --progress (procenta na stderr), --pretty, --out SOUBOR,
                 --temp SLOŽKA, --workers N
```

Soubory zapisuje jen `dts merge`, všechny ostatní příkazy jen čtou.

**Výstup je vždy jeden objekt JSON** na stdout (UTF-8), i po chybě:

| Pole | Význam |
|---|---|
| `tool`, `version`, `schema`, `command` | `trackforge_core`, verze jádra, verze tohoto formátu (zvyšuje se jen při nekompatibilní změně), příkaz |
| `ok` | `true` = příkaz proběhl (odmítnutí jako `refused_cut` je normální výsledek); `false` = chyba |
| `error` | když je `ok` `false`: `code` (`not_found` = zadaný soubor nebo složka neexistuje, `cancelled`, `unexpected` nebo druh chyby: `ToolError`, `ProbeError`, `ValueError`, `OSError`…) a `message` |
| `events` | `solve` a `verify`: průběh měření jako kódy a čísla (viz níže) |

**Návratový kód:** 0 = příkaz proběhl, 1 = chyba, 2 = chybné argumenty, 130 = zrušeno (Ctrl+C zastaví i běžící nástroj).

### `probe`

`files[]`: `path`, `duration`, `audio[]` (`idx` = index ffprobe, `mkv_id`, `lang_raw` (sjednocený: cze, eng, slo…),
`title_raw`, `codec`, `channels`, `bit_rate`, `bit_rate_est` (odhad u bezztrátových stop bez statistik),
`is_default`, `is_ad`, `is_comm`), `subs[]` (`idx`, `mkv_id`, `lang_raw`, `title_raw`, `codec`, `forced`,
`is_default`, `is_sdh`, `is_comm`, `frames`), `mkv_v` (ID skutečných videostop podle mkvmerge, bez obrázků obalu).

### `roles`

`files[]`: `path`, `duration`, `note` (`fewer_than_two_audio_tracks` nebo `null`) a `tracks[]` s `idx`, `mkv_id`,
`lang`, `codec`, `channels`, `title` a:

| Pole | Hodnoty |
|---|---|
| `role` | `main` (hlavní), `same` (stejný mix), `commentary` (komentář), `ad` (popis pro nevidomé), `score` (jen hudba), `other` (jiný dabing nebo mix), `unknown` |
| `label_role` / `audio_role` | role podle označení (příznak, název) / podle zvuku, nebo `null` |
| `confidence` | `certain`, `high`, `medium`, `by_label`, `none` (jistá, vysoká, střední, podle názvu, -) |
| `mismatch` | označení a zvuk si odporují |
| `propose_remove` | navrženo k odebrání (komentář, popis pro nevidomé) |
| `reason` | `label_confirmed`, `label_but_sounds_like`, `label_but_same`, `label_unclear`, `label_unverified`, `unlabeled_by_audio`, `audio`, `only_track_of_language`, `not_measured` |
| `audio_reason` | `main_of_language`, `audio_same`, `audio_ad`, `audio_commentary`, `audio_other`, `audio_failed` |
| `metrics` | `match` (% úseků po 100 ms, které zní jako hlavní stopa), `extra` (% s řečí navíc), `lag_ms`, `points` |
| `text` | totéž jednou větou v jazyce `--lang` |

### `solve` a `verify`

Model synchronizace je `t_dobrý = delay + t_dabing / tempo` (sekundy; kladný posun pustí dabing později).

`solve` vrací `status`:

| `status` | Význam |
|---|---|
| `verified` | ověření po celé délce filmu prošlo |
| `unverified` | ověření neprošlo: výsledek odmítnout, nebo nechat rozhodnout člověka |
| `optical_unverified` | optický režim (střihy v obraze), zvukem neověřeno |
| `refused_cut` | skok v posunu (jiný sestřih); `message`: `offset_before`, `offset_after`, `around_pct` |
| `refused_parts` | málo souhlasných měření; `message`: `valid`, `points` |

Dále `tempo`, `delay`, `drift`, `source` (`prescan` = standardní převod snímkování, `radar`), `candidate`
(`1:1`, `25>23.976`, `24>23.976`, `25>24`, `23.976>25`, `24>25`, `23.976>24`, `nonstandard`), `method`,
`verification`, `radar` (`all`, `valid`, `win_sec`, `points`, `kind`, `cut_suspect`), `durations`, `pair` (`good`,
`bad`, `lang`).

`verification` (`verify` ho vrací přímo): `passed` a `checks[]` s `role` (`reference` = dvojice, na které se
synchronizace měřila), `rule` (`legacy`), `passed`, `tol`, `ok`, `measured`, `median`, `jumps` a `points[]` (`pct`,
`t_good`, `window`, `offset` = odchylka od modelu v sekundách nebo `null`, `quality`, `method`, `psr`, `counted`, `note`).

Události (`events[]`, pole `code`): `prescan.start`, `prescan.candidate`, `prescan.found`, `prescan.confirmed`,
`prescan.rejected`, `prescan.none`, `verify.result`, `radar.point`, `measure.error`, `radar.cut_suspect`,
`radar.stable`, `radar.rescue`, `tempo.candidates`, `tempo.nonstandard`, `candidate`, `solve.chosen`. Desktopová
aplikace z přesně těchto událostí skládá svůj log.

### `dts scan`, `dts verify`, `dts merge`

DTS-HD MA a HRA v sobě nesou klasické jádro DTS. HandBrake a některé ripovací programy umí to jádro zapsat i jako
samostatnou stopu, takže je v souboru dvakrát. Sloučení samostatnou kopii odebere; přehrávače, které DTS-HD neumí,
najdou jádro uvnitř DTS-HD.

1. **Párování** (stejné pravidlo jako HB Cluster): stejný jazyk; jádro 5.1 patří k DTS-HD 5.1 nebo 7.1, stereo DTS
   (komentář) nikdy k 5.1 / 7.1; každé DTS-HD dostane nejvýš jedno jádro. Při více možnostech rozhodne sousední stopa
   a stejný počet rámců.
2. **Důkaz** (jedno úplné čtení): každý rámec samostatného jádra musí být bit po bitu stejný jako jádro uvnitř DTS-HD
   (bitstream filtr FFmpeg `dca_core`), ve stejném pořadí a ve stejném čase (±3 ms: MKV ukládá celé milisekundy a každou
   stopu zaokrouhluje zvlášť; rámec DTS trvá 10,67 ms). Jádro smí být kratší; navíc smí mít nejvýš 2 rámce a jen na
   samém začátku nebo konci. Jádro se stejným zvukem v jiném, stále stejně posunutém čase se ohlásí i s posunem
   (`core_shifted`) – jedna ze stop má jinou synchronizaci, proto zůstane, jak je. Cokoli jiného nebo chyba čtení
   jádro odmítne.
3. **Sloučení** přes mkvmerge, jen ověřená jádra: když má soubor víc dvojic a projdou jen některé, ostatní jádra zůstanou
   (`skipped`). Všechno ostatní zůstane: obraz, ostatní zvuk, titulky, kapitoly, přílohy, globální tagy, názvy
   a příznaky stop. Pokud bylo výchozí stopou jádro, dostane příznak Default stopa DTS-HD.
4. **Kontrola** (jedno úplné čtení výsledku): každá ponechaná stopa rámec po rámci stejná jako v originálu (obraz po
   odstranění sad parametrů, které mkvmerge může přidat; časy zvuku a titulků se smí lišit zaokrouhlením do 5,5 ms,
   nikdy posunem celé stopy), kapitoly, přílohy, globální tagy, názvy a příznaky stop.
5. **Výsledek:** nový soubor `<název>.dts_slouceno.mkv` vedle originálu. S `--in-place` se originál nahradí – až po
   prošlé kontrole, přes dočasný soubor ve stejné složce a po kontrole volného místa. `--in-place` nepoužívejte
   u souborů, které ještě sdílíte (torrenty): změní se jejich obsah.

`dts scan` čte jen hlavičky souborů. `totals`: `files`, `bytes`, `files_with_pairs`, `pairs`, `bytes_with_pairs`,
`saving`, `saving_estimated_files`, `frames_mismatch_pairs`, `frames_unknown_pairs`, `errors`, `groups` (podsložky),
`truehd_ac3_files`, `truehd_ac3_bytes` (TrueHD + AC3 se jen hlásí: TrueHD v MKV jádro AC3 nenese, takže není co
slučovat). `files[]` (s páry nebo chybou, `--all` = všechny): `path`, `size`, `duration`, `saving`, `error`,
`truehd_ac3`, `pairs[]` (`hd`, `core` (stopa: `idx`, `lang`, `channels`, `profile`, `bit_rate`, `frames`, `bytes`,
`default`, `title`), `saving`, `saving_estimated`, `frames_equal`, `frames_diff`). `--report SLOŽKA` zapíše
`dts_report.md`, `dts_report.csv` a `dts_report.json`.

`dts verify`: `files[]` s `path`, `pairs`, `ok`, `error` a `proof[]`: `hd`, `core`, `ok`, `matched`, `mismatched`,
`core_frames`, `hd_frames`, `lead_extra`, `trail_extra`, `interior_missing`, `hd_extra`, `found_pct` (% rámců jádra,
jejichž obsah je kdekoli v DTS-HD) a `shift_ms` (stálý posun, čas jádra − čas DTS-HD, kladný = samostatné jádro hraje
později; `null` = bez posunu nebo jiný zvuk).

`dts merge`: `scan_totals`, `totals` (`files`, `merged`, `partial`, `refused`, `errors`, `saved`) a `results[]`:
`path`, `status` (`merged` – i když se odebrala jen některá jádra –, `nothing`, `refused`, `error`, `cancelled`),
`reason`, `detail`, `out_path`, `in_place`, `size_before`, `size_after`, `saved`, `pairs`, `proof`, `default_moved`,
`skipped` (jádra, která v souboru zůstala: `hd`, `core`, `lang`, `reason`, `shift_ms`), `seconds`. Důvody: `no_pairs`,
`probe_failed`, `ffmpeg_without_dca_core`, `output_exists`, `no_space`, `read_error`, `core_differs`, `core_shifted`,
`track_map_failed`, `mux_failed`, `read_error_output`, `check_streams`, `check_packets`, `check_meta`,
`check_chapters`, `check_tags`, `check_attachments`, `source_changed`, `tool_failed`, `os_error`.

## Z Pythonu

```python
from trackforge_core import Ctx, Tools
from trackforge_core import dts, roles, sync
from trackforge_core.measure import Track

ctx = Ctx(tools=Tools.find(ffmpeg=r"C:\ffmpeg\bin\ffmpeg.exe"), cancel=lambda: stop_requested,
          progress=lambda x: print(f"{x:.0%}"), on_event=print)
tracks, result, duration = roles.analyze_file(ctx, "film.mkv")
sol = sync.solve_sync(ctx, Track("dobry.mkv", 1), Track("dabing.mkv", 1), dur_dobry, dur_dabing,
                      sync.SolveOptions(mode="envelope"))
report = dts.scan(ctx, ["/filmy"])
```

Zrušení vyvolá `trackforge_core.Cancelled` a zastaví běžící nástroj; selhání nástroje vyvolá `ToolError`.

## Měření: připraveno na další verze

Měření je rozdělené na tři části, aby další verze mohla změnit jednu z nich beze změny volajících:

| Část | Teď | Plán |
|---|---|---|
| `Signal` – co se měří | `mix="full"` (všechny kanály smíchané do mono), `feature="raw"` nebo `"onset"` | měření bez středového kanálu (`no_center`, `side`, `auto`) |
| `Rule` – kdy ověření projde | `legacy`: 8 oken po 40 s, 80 / 120 ms, aspoň 75 % změřených bodů | kotvy s odolnou mírou kvality (`psr`, `min_quality`); slabé body se nepočítají (`counted`, `note`) |
| `Check` – která dvojice stop se ověřuje | `reference` | i přidávaná stopa (`added`) a dabing proti dabingu (`dub_vs_dub`); skoky v `jumps` |
