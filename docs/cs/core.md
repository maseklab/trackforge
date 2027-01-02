# Jádro TrackForge (`trackforge_core`)

[← README](../../README.cs.md) · [English](../core.md)

Výpočetní část TrackForge jako balík v Pythonu bez okna. Stejný kód používá desktopová aplikace, příkazová řádka
i [HB Cluster](https://github.com/maseklab/hb-cluster), takže se jejich výsledky nemohou rozejít.

- **Bez okna a bez nastavení:** jádro nečte nastavení žádné aplikace. Cesty k nástrojům a volby dostává (`Ctx`, `Tools`).
- **Jen numpy.** Vzájemná korelace a převzorkování jsou napsané v numpy (desktopová aplikace dřív používala SciPy;
  výsledky se shodují až na zaokrouhlení desetinných čísel). Vyplnění začátku zvuku funguje i bez numpy, viz `gap fix`.
- **Jen relativní importy:** balík funguje i jako kopie pod jiným názvem.
- **Verze uvnitř:** `trackforge_core.__version__` (stejná jako aplikace), verze formátu JSON `trackforge_core.SCHEMA`.

## Příkazová řádka

```
python -m trackforge_core [volby] <příkaz> ...

  probe SOUBOR...                       stopy souborů tak, jak je čte desktopová aplikace
  roles CESTA... [--no-audio]           komentáře a zvukový popis mezi zvukovými stopami
  subs CESTA...                         forced, SDH a komentáře mezi titulky, forced titulky uvnitř PGS (čte celé soubory)
  ocr CESTA... [--langs JAZYK,JAZYK] [--srt SLOŽKA]
                                        obrázkové titulky (Blu-ray, DVD) přečtené jako text, s titulky, kterými si není jistý
                                        (filmy, soubory .sup a .idx; čte celé soubory)
  solve DOBRÝ DABING [--points 5|10|15|25] [--mode classic|envelope|optical] [--rule anchors|legacy]
                [--add IDX...] [--keep-good IDX...] [--no-fps] [--repair SLOŽKA]
                                        tempo a posun dabingu + ověření po celé délce filmu
  verify DOBRÝ DABING --tempo T --delay D [--mode classic|envelope] [--rule anchors|legacy]
                [--add IDX...] [--keep-good IDX...]
                                        ověření zadaného tempa a posunu
  map DOBRÝ DABING [--add IDX...] [--no-picture] [--no-fps]
                                        kde je v dabingu která část filmu: jiný sestřih, jiná rychlost, drobné skoky
                                        (čte oba soubory od začátku do konce)
  own CESTA... [--langs JAZYK,JAZYK] [--limit 120] [--quick]
                                        sedí dabing hotových filmů na původní znění vedle něj? (z každého filmu čte jen části,
                                        celý film jen když se neshodnou; s --quick nikdy)
  pair FILM... --with SOUBOR... [--langs JAZYK,JAZYK]
                                        který soubor patří ke kterému filmu, podle zvuku: díly, jejichž názvy nic neříkají
                                        (z filmů čte kousky, soubory s dabingem od začátku do konce)
  quality CESTA...                      jak dobré zvukové stopy opravdu jsou: jak vysoko sahají, co je v kanálech, šum
  health CESTA... [--how quick|read|decode]
                                        jsou soubory celé? jen hlavička, nebo každý paket a dekódovaný zvuk, nebo i obraz
  dts scan CESTA... [--report SLOŽKA] [--all]   jádra DTS: kolik souborů, jak velké, kolik místa se ušetří
  dts verify CESTA...                   jádra DTS: úplný důkaz a kontrolní stopa u posunutého jádra (čte celé soubory)
  dts merge CESTA... [--in-place] [--suffix .dts_slouceno] [--accept-shifted]
                                        jádra DTS: odebrat samostatné jádro po důkazu a kontrole
  gap scan CESTA... [--min 2.0] [--all]  zvuk, který začíná pozdě (Plex), a záložní AC-3 se ztraceným posunem
  gap fix CESTA... [--min 2.0] [--in-place] [--suffix .bez_mezery]
                                        doplní začátek tichem
  tools status                          je sada nástrojů této verze na disku? (nikam se nepřipojuje)
  tools install [--file ARCHIV]         stáhne sadu nástrojů (nebo ji vezme ze souboru), ověří ji a přepne na ni

solve / verify / map:  --ref-good IDX --ref-bad IDX   referenční stopy (index ffprobe), jinak se vyberou samy
                 --rule                         anchors (výchozí) nebo legacy (8 oken po 40 s jako do 0.35.0-dev.2)
                 --add IDX...                   stopy z DABINGU, které se přidají: každá se ověří proti DOBRÉMU
                 --keep-good IDX...             stopy, které z DOBRÉHO zůstanou (stopa stejného jazyka se ověří
                                                proti přidávané); výchozí všechny zvukové stopy DOBRÉHO
                 --no-fps                       nepoužít snímkování videí (solve)
                 --repair SLOŽKA                přidávaná stopa AC-3 / E-AC-3, která plave nebo skáče, se bez převodu
                                                opraví do této složky (solve)
roles / subs / ocr / dts / own / quality / health: --no-recursive   jinak se ve složkách hledají .mkv i v podsložkách
Volby:           --ffmpeg --ffprobe --mkvmerge --mkvextract --mkvpropedit   cesty k nástrojům (jinak sada nástrojů,
                                                jinak PATH)
                 --tools auto|set|path          které nástroje: sada, když je stažená / jen sada / nikdy sada
                 --tools-dir SLOŽKA             složka se sadami nástrojů
                 --lang cs|en (textová pole), --progress (procenta a kroky na stderr), --pretty, --out SOUBOR,
                 --temp SLOŽKA, --workers N
```

Filmy zapisuje jen `dts merge` a `gap fix`; `solve --repair` zapisuje nové stopy a `ocr --srt` soubory SRT do své složky; `tools install`
zapisuje jen do složky se sadami nástrojů; všechny ostatní příkazy jen čtou.

**Výstup je vždy jeden objekt JSON** na stdout (UTF-8), i po chybě:

| Pole | Význam |
|---|---|
| `tool`, `version`, `schema`, `command` | `trackforge_core`, verze jádra, verze tohoto formátu (zvyšuje se jen při nekompatibilní změně), příkaz |
| `ok` | `true` = příkaz proběhl (odmítnutí jako `refused_cut` je normální výsledek); `false` = chyba |
| `error` | když je `ok` `false`: `code` (`not_found` = zadaný soubor nebo složka neexistuje, `cancelled`, `unexpected` nebo druh chyby: `ToolError`, `ProbeError`, `ValueError`, `OSError`…) a `message` |
| `tools` | které nástroje se použily: `source` (`set`, `own`), `set`, `wanted` (sada této verze), `verified` (`true`, jen když je všech pět programů ze sady této verze) a `versions` – verze programů |
| `events` | `solve` a `verify`: průběh měření jako kódy a čísla (viz níže) |

**Návratový kód:** 0 = příkaz proběhl, 1 = chyba, 2 = chybné argumenty, 130 = zrušeno (Ctrl+C zastaví i běžící nástroj).

### `tools`

Každá verze jádra má přesně danou jednu sadu nástrojů (`trackforge_core/toolset.json`): FFmpeg, FFprobe, `mkvmerge`,
`mkvextract` a `mkvpropedit`, sestavené a vyzkoušené v tomto repozitáři. `install` stáhne archiv pro daný systém, ověří
SHA-256 archivu i každého programu, nechá všech pět programů udělat malou zkušební práci a teprve pak na sadu přepne.
Když cokoli selže, nic se nezmění a zůstane poslední funkční sada. Na disku zůstávají dvě nejnovější sady.

`toolset`: `state` (`ready` = sada této verze, `older` = jen poslední funkční sada, `missing`, `unsupported` = pro tento
systém sada není), `wanted`, `set`, `dir`, `root`, `versions`, `tools` (cesty). Kódy chyb: `toolset_platform`,
`toolset_network`, `toolset_checksum`, `toolset_file` (zadaný soubor není sada této verze), `toolset_archive`,
`toolset_trial` (nové programy se nespustily), `toolset_space`, `toolset_disk`, `toolset_missing` (`--tools set` bez
sady).

Složka: `%LOCALAPPDATA%\TrackForge\tools`, na Linuxu `~/.local/share/trackforge/tools`; jiná přes `--tools-dir` nebo
proměnnou `TRACKFORGE_TOOLS_DIR`. Bez internetu stačí zkopírovat archiv `tf-tools-…` z vydání a použít
`tools install --file`.

### `probe`

`files[]`: `path`, `duration`, `audio[]` (`idx` = index ffprobe, `mkv_id`, `lang_raw` (sjednocený: cze, eng, slo…),
`title_raw`, `codec`, `channels`, `bit_rate`, `bit_rate_est` (odhad u bezztrátových stop bez statistik),
`is_default`, `is_ad`, `is_comm`), `subs[]` (`idx`, `mkv_id`, `lang_raw`, `title_raw`, `codec`, `forced`,
`is_default`, `is_sdh`, `is_comm`, `frames`), `mkv_v` (ID skutečných videostop podle mkvmerge, bez obrázků obalu).

**Nahrávky** (proudy MPEG: `.ts`, `.m2ts`, `.mpg`). FFmpeg a mkvmerge v nich vidí stopy v jiném pořadí, párují se proto podle čísla proudu;
stopa, kterou mkvmerge neumí přečíst, se vynechá. Jejich časy nezačínají od nuly: FFmpeg je nechá, mkvmerge ne, a posun změřený jedním je
pro druhý špatně. Příkazy `solve`, `verify` a `map` proto nahrávku odmítnou se zprávou `recording`. V Pythonu ji pozná
`recording.is_recording(ctx, path)`, `recording.needs_mkv(ctx, path)` navíc i MP4, ze kterého se bez převodu vystřihl kus (to odstřižené je
schované před nulou), a `recording.as_mkv(ctx, path, folder)` takový soubor bez převodu přepíše do MKV a vrátí jeho cestu (stejnou
nahrávku jen jednou; `RecordingError.code`: `no_space`, `unreadable`).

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

### `subs` (od 0.35.0-dev.10)

`files[]`: `path` a `tracks[]` s `idx`, `mkv_id`, `lang`, `codec`, `title`, označením `forced`, `sdh`, `comment` a:

| Pole | Hodnoty |
|---|---|
| `role` / `label` | `full` (plné), `forced`, `sdh`, `commentary`, `unknown` / role podle označení, nebo `null` |
| `confidence` | `certain`, `high`, `medium`, `label` (jen podle označení), `none` |
| `mismatch` | označení říká něco jiného, nebo zvláštní stopa označení nemá |
| `n`, `n_forced` | počet titulků, z toho se značkou forced (PGS, VobSub) |
| `forced` | `none`, `some`, `all`, `unknown`, u textových titulků prázdné |
| `extractable` | forced je jen část titulků: dají se vytáhnout jako samostatná stopa |
| `why`, `note`, `text`, `forced_text` | důvod jako kód s čísly, jak sedí označení, obojí jako věty podle `--lang` |

### `solve` a `verify`

Model synchronizace je `t_dobrý = delay + t_dabing / tempo` (sekundy; kladný posun pustí dabing později).

`solve` vrací `status`:

| `status` | Význam |
|---|---|
| `verified` | ověření po celé délce filmu prošlo, stejně jako kontrola každé přidávané stopy |
| `unverified` | ověření neprošlo: výsledek odmítnout, nebo nechat rozhodnout člověka; `message.reason` říká proč (viz níže, `added` = přidávaná stopa nesedí, `track`, `lang`, `verdict`, `where` a neúspěšné kontroly v `message.checks`); `message.refined` = `true`, když je posun medián několika jednoznačných míst, která se shodují (lepší návrh než radar) |
| `optical_unverified` | optický režim (střihy v obraze), zvukem neověřeno |
| `refused_cut` | skok v posunu (jiný sestřih); `message`: `offset_before`, `offset_after`, `around_pct` |
| `refused_parts` | málo souhlasných měření; `message`: `valid`, `points` |

Dále `tempo`, `delay`, `drift`, `source` (`start` = pár krátkých míst, `prescan` = standardní převod snímkování, `radar`), `candidate`
(`1:1`, `25>23.976`, `24>23.976`, `25>24`, `23.976>25`, `24>25`, `23.976>24`, `nonstandard`), `method`,
`verification`, `radar` (`all`, `valid`, `win_sec`, `points`, `kind`, `cut_suspect`), `durations`, `pair` (`good`,
`bad`, `lang`, `lang_bad`), `rule`, `fps` (`good`, `bad` nebo `null`) a `added[]` (`idx`, `lang`, `same_lang_good`).

`relation` říká, podle čeho jsou soubory srovnané: `sound` (zvuk) nebo `picture` (obraz, viz *Přidávaný dabing*). `added_tracks[]` je to,
co se ví o každé přidávané stopě:

| Pole | Význam |
|---|---|
| `track`, `lang`, `ok` | index ffprobe v souboru s dabingem, jazyk, zda se smí použít |
| `verdict` | `fits` (sedí), `offset` (stálý posun), `drifts` (plave), `jumps` (skáče), `contradiction` (rozpor), `unmeasurable` (nejde změřit) |
| `via` | `direct` = změřeno proti kvalitnímu filmu, `dub_file` = přes originál z jejího souboru |
| `extra` | sekundy, které se u téhle stopy přičtou k `delay` |
| `where` | proti čemu je vidět plavání nebo skok: `good` (kvalitní film), nebo `own` (originál z jejího souboru) |
| `repaired`, `path`, `delay_ms` | opravená stopa a její posun ve filmu (místo `delay` a `extra`) |
| `inserted`, `dropped`, `edits[]`, `share` | vložené tiché a vynechané rámce, místa (`t`, `frames`, `level` v dB), podíl míst do 40 ms po opravě |
| `unsure[]` | úseky (`from`, `to` v sekundách kvalitního filmu, `jump` v s), kde je místo skoku jen odhad a je potřeba je poslechnout; `ok` je pak `false`, stopa je `repaired` a `status` zůstane `unverified` |
| `repair_error`, `repair_detail` | proč se neopravila: `format`, `tempo`, `few_places`, `hole`, `cut`, `too_many`, `read_error`, `frames`, `check`, `tool` |

`verification` (`verify` ho vrací přímo): `passed` a `checks[]`:

| Pole | Význam |
|---|---|
| `role` | `reference` = dvojice, na které se synchronizace měřila; `added` = přidávaná stopa proti referenční stopě kvalitního souboru; `dub_vs_dub` = proti stopě stejného jazyka, která z kvalitního souboru zůstane; `added_vs_bad_ref` = proti originálu z jejího souboru; `picture` = obraz obou souborů |
| `rule` | `anchors`, `anchors_added`, `anchors_own`, `picture` nebo `legacy` |
| `passed`, `reason` | proč neprošlo: `few_anchors`, `jump`, `inconsistent`, `drift`, `spread`, `offset` (viz Měření); u obrazu `no_picture`, `few_places`, `picture_differs` |
| `replaced` | `true` = neprošla nebo nic neřekla, ale stopa se ověřila jinak |
| `ok`, `measured`, `total` | jednoznačná místa, která se shodují / jednoznačná místa / změřená místa (`legacy`: body v toleranci / změřené body) |
| `median`, `tol` | medián odchylky od modelu u míst, která se shodují (s), tolerance kolem něj |
| `jumps[]` | `pct`, `t`, `before`, `after`, `size` (s), `n_before`, `n_after`, `consistent` (obě části se uvnitř shodují) |
| `limits` | meze pravidla, změřený `drift` (s) a `long_window` / `long_used`, když se použila dlouhá okna |
| `track` | index ffprobe kontrolované stopy dabingu |
| `points[]` | `pct`, `t_good`, `window`, `offset` (odchylka od modelu v sekundách nebo `null`), `quality`, `psr`, `method` (měřený signál: `no_center`, `side`, `full`, `noise`, `…+wave` = zpřesněno průběhem vlny), `counted`, `note` (`low_psr`, `read_error`, `silence`, `before_start`), `extra` (všechny signály místa) |

### `map` (od 0.36.0-dev.3)

`pair` a `fps` jako u `solve` a `tracks[]`, jedna položka na každou přidávanou stopu: `track`, `lang`, `status` (`verified`, `unverified`,
`not_found`), `message` (`reason`: `little` = z dabingu je míň než polovina filmu, `few_places`, `scatter` = místa jedné části se
neshodují, `hole` = dlouhý úsek bez jednoznačného místa (`from`, `to`), `unsure` = `places[]`, které musí poslechnout člověk, i tam, kde několik jednoznačných míst za sebou leží vedle své části, `picture` =
srovnané jen podle obrazu, `voices` říká, jestli spolu aspoň mluví hlasy obou jazyků), `via` (`direct`, `dub_file`, `picture`), `text`
a `reason_text` podle `--lang` a `map`:

| Pole | Význam |
|---|---|
| `tempo` | jako u `solve`, s přesností asi na miliontinu |
| `parts[]` | `a`, `b` = odkud kam v kvalitním filmu (s), `delay` (v téhle části platí `t_dobrý = delay + t_dabing / tempo`), `clear` / `points` (jednoznačná z měřených míst), `quality`, `curve[]` (místo, odchylka od `delay` v s, jednoznačnost), `gain` (jen krátké části: o kolik líp vysvětluje zvuk než její sousedé; pod 45 je místo v `unsure`) |
| `joins[]` | mezi dvěma částmi: `a` → `b` v kvalitním filmu (víc než 0 = tenhle úsek v dabingu není), `c` → `d` v dabingu (tenhle úsek se vynechá), `early`, `late` (místo leží mezi nimi), `loud` (s zvuku v tomhle rozmezí), `by` = `sound` (zvuk) nebo `picture` (obraz) |
| `share`, `clear`, `speech` | podíl filmu, který se v dabingu našel; jak jednoznačná je vteřina jeho zvuku a hlasů |
| `tried[]` | vyzkoušené rychlosti: tempo, podíl oken, skóre |

**Místa střihu** se hledají i v obraze (`trackforge_core.align.cuts`): obraz posune místo na přesný snímek, doplní krátkou scénu, kterou zvuk
přehlédl, vynechá část, která jen podobně zní, ale ukazuje něco jiného, a najde, kde film v záznamu s reklamami kolem opravdu začíná a končí.
Od 0.36.0-dev.9 pozná i reklamu na místě chybějící scény a něco jiného před dabingem nebo za ním, když je v něm jen prostředek filmu. U části,
které obraz potvrdil oba konce, už na `gain` nezáleží.

**Podle obrazu** (od 0.36.0-dev.8). Když zvuk neříká dost (`not_found`, `little`, `few_places`, `scatter`, `hole`) nebo mu obraz odporuje,
porovná se obraz obou souborů od začátku do konce (`align.sight`, `align.seen`): nejdřív klíčové snímky kvalitního filmu s celým dabingem –
už podle toho se pozná jiný film –, potom asi deset snímků za vteřinu kvalitního filmu určí posun každé části na pár milisekund a místo
každého střihu na snímek. Z filmu většího než 1280 × 800 se podruhé čte jen asi čtvrtina: okolí míst střihu a mezi nimi pár vteřin každé
půl minuty. Nevadí výřez 4:3 ze širokého obrazu ani výřez, který po obrazu jezdí, jiné pruhy, logo, šum a HDR proti SDR. Podél známých částí
se pak změří zvuk (`align.along`): tisíce slabých míst dohromady ukážou, co žádné jednotlivé neukáže, i to, kde je zvuk dřív nebo později než
jeho vlastní obraz. Jako `verified` projde jen dabing, který zvuk potvrdil v každém úseku filmu. `--no-picture` to celé vynechá.

**Rychlý začátek** (od 0.36.0-dev.9, jen se `SolveOptions(start=True)`, v příkazové řádce tedy ne): čtyřicet sekund filmu na nejvýš deseti místech se
hledá v dabingu do minuty a půl od svého místa, ve všech pásmech dohromady (`trackforge_core.start`). Když tři místa řeknou totéž, výsledek se ověří po celé
délce filmu jako každý jiný; když ne, nebo když neplatí, měří se dál jako bez něj. Většina běžných dabingů je hotová po přečtení čtvrtiny. `radar=False`:
radar se potom neptá (volající stejně přečte oba filmy celé).

**Začátek a konec** (od 0.36.0-dev.9, jen se `SolveOptions(edges=True)`, v příkazové řádce tedy ne): místo, které nic neříká, není nic zvláštního, lidé
tam mluví. Neříká ale nic ani tam, kde je dabing úplně jinde, a první a poslední tři procenta filmu se neměří vůbec. Začátek, konec a úseky delší než
čtyři minuty bez jediného jednoznačného místa se proto poslechnou ještě jednou po půlminutách, které se hledají do minuty a půl od svého místa
(`trackforge_core.stray`). Když se sousední kusy jednoznačně najdou jinde, všechny o stejný posun, kontrola neprojde: `reason` je `jump` a `limits.stray`
řekne kde: [{`from`, `to` (s filmu), `by` (s)}].

Události (`events[]`, pole `code`): `start.look`, `start.found`, `start.none`, `start.rejected`, `stray.look`, `stray.found`, `prescan.start`, `prescan.candidate`, `prescan.found`, `prescan.confirmed`,
`prescan.rejected`, `prescan.none`, `prescan.same_fps`, `prescan.fallback`, `verify.result` (u přidávaných stop
s popiskem `added`, `corrected` s přičteným posunem, `repaired`), `added.result`, `picture.start`, `repair.start`, `repair.read`,
`repair.curve`, `repair.check`, `repair.result`, `radar.point`, `measure.error`, `radar.cut_suspect`, `radar.stable`, `radar.rescue`,
`tempo.same_fps`, `tempo.candidates`, `tempo.nonstandard`, `tempo.fallback_1to1`, `candidate`, `solve.chosen`.
Desktopová aplikace z přesně těchto událostí skládá svůj log.

### `own` (od 0.36.0-dev.4)

`files[]`, jedna položka na každý film: `path`, `error` (proč se nepodařil přečíst, jinak `null`), `ref` a `lang` (stopa, se kterou se dabing
porovnává: ta, která je označená jako původní, jinak nejlepší v jiném jazyce; `null` = není s čím porovnat), `tag` (co v souboru říká
`AUDIO_SYNC_CHECK`) a `tracks[]`:

| Pole | Význam |
|---|---|
| `track`, `lang`, `codec`, `channels`, `title` | dabing (`track` = index z ffprobe) |
| `status` | `fits` = sedí; `moved` = celý o stejný posun; `speed` = ujíždí; `parts` = skáče; `unknown` = nic jednoznačného nebylo slyšet |
| `sure` | `false` = nejdřív se na to má podívat člověk |
| `worst_ms` | jak nejdál od svého místa dabing je (do `--limit` se počítá jako sedící) |
| `via` | `places` (jednotlivá místa), nebo `whole` (film se přečetl od začátku do konce) |
| `map`, `message` | jako u `map`; `null`, když dabing sedí |
| `places[]` | jednoznačná místa: s filmu, rozdíl proti původnímu znění v s, jednoznačnost |

### `pair` (od 0.36.0-dev.5)

`pairs[]`: `film`, `dub` (cesty), `hits` z `of` (okna filmu, která se v souboru našla ve stejném pořadí a se stejnými rozestupy; méně než 4 = našlo se až
porovnáním celých filmů), `tempo` a `sure` (`false` = skoro stejně dobrý je i jiný soubor). `errors` = soubory, které se nepodařilo přečíst (cesta →
důvod). Soubor se dvěma díly patří k oběma filmům; filmy a soubory bez protějšku v seznamu nejsou. Dvojice říká jen to, co patří k sobě – posun
změří `solve` nebo `map`.

### `quality` (od 0.36.0-dev.5)

`files[]`: `path`, `error` a `tracks[]`:

| Pole | Význam |
|---|---|
| `track`, `lang`, `codec` | stopa (`track` = index z ffprobe) |
| `top_khz` | jak vysoko zvuk sahá: 20 a víc = disk, kolem 16 = MP3 a starší televize, pod 10 = kazeta |
| `layout`, `spread`, `empty[]` | co v kanálech opravdu je (`mono`, `stereo`, `3.0`, `5.1`, `7.1`), jestli je 5.1 jen roztažené stereo a které kanály jsou prázdné |
| `noise_db` | jak hluboko pod hlasitými místy je šum (25 = kazeta, 40 = čistý zvuk); `null` = žádný není slyšet |
| `loud_db`, `clipped` | úroveň hlasitých míst, podíl uříznutých vzorků |
| `grade`, `score`, `text` | `good`, `fair`, `poor` (dobrý, ucházející, špatný); jedno číslo pro výběr mezi dvěma kopiemi dabingu; totéž jako věta v `--lang` |

### `health` (od 0.36.0-dev.7)

`files[]`: `path`, `error`, `state` (`ok`, `warn`, `bad`), `how` a:

| Pole | Význam |
|---|---|
| `problem`, `detail` | proč je film `bad`: `missing`, `incomplete` = soubor se nedokopíroval nebo nestáhl, `duration`, `no_video`, `no_audio` (hlavička), `holes` = kus filmu chybí, `ends_early` = film končí o víc než 10 s dřív, než říká hlavička, `unreadable` = nejde přečíst |
| `duration`, `ends` | délka podle hlavičky, konec posledního paketu (s) |
| `short`, `size` | kolik bajtů na konci souboru chybí a kolik jich má mít |
| `thin[]` | zvukové stopy, ve kterých někde chybí `s` sekund zvuku, podle údajů z mkvmerge; kde to je, řekne `read` |
| `holes[]` | místa, kde není obraz ani žádný zvuk: `a`, `b` (s) |
| `track_holes[]` | místa, kde chybí jen jedna zvuková stopa: `idx`, `lang`, `codec`, `a`, `b`; `end` = stopa tam končí, i když film pokračuje |
| `early[]` | zvukové stopy, které skončí dřív než závěrečné titulky, což bývá v pořádku: `idx`, `lang`, `codec`, `a` (kde), `s` (kolik sekund před koncem) |
| `errors[]` | vadná místa: `what` (`sound`, `picture`, `file`), `codec`, `idx`, `lang`, `t` až `to` (s), `n` hlášení; nejvýš 12, `more_errors` = kolik dalších |
| `late[]`, `pictures` | stopy, které začínají pozdě (opraví je `gap fix`), obaly uložené jako obrazová stopa |
| `texts[]` | totéž jako věty v `--lang` |

`quick` (výchozí) čte jen hlavičku a velikost souboru (asi vteřina), `read` celý soubor jednou a dekóduje zvuk, `decode` dekóduje i obraz. Nic se nezapisuje ani neopravuje.

### `ocr` (od 0.36.0-dev.6)

`files[]`: `path`, `error` a `tracks[]`. Z filmu se čtou stopy, jejichž jazyk nemá titulky jako text; vynucené titulky jedné stopy jsou v seznamu jako
samostatná stopa.

| Pole | Význam |
|---|---|
| `idx`, `mkv_id`, `lang`, `codec`, `title` | stopa (`idx` = index z ffprobe, `mkv_id` = číslo v mkvmerge) |
| `role` | `full` = celé titulky, `forced` = vynucené, `sdh` = pro neslyšící (pozná je i podle toho, co je v nich napsané), `comment` = komentář |
| `status` | `read` = přečteno; `empty` = žádné titulky; `strange` = písmo, které nezná; `failed` = chyba (`detail` = proč) |
| `captions`, `cues` | titulků ve stopě, titulků s textem |
| `sure`, `doubt` | jak moc si je celkově jistý (0 až 1), kolik titulků má někdo prohlédnout |
| `doubtful[]` | tyto titulky: `start` (s), `text`, `sure` |
| `srt` | soubor zapsaný s `--srt` |

Čte 22 jazyků psaných latinkou, mezi nimi češtinu, slovenštinu, polštinu, maďarštinu, němčinu, francouzštinu, španělštinu a angličtinu. Jak se
písmena učila, popisuje [`scripts/ocr`](../../scripts/ocr/README.md).

### `dts scan`, `dts verify`, `dts merge`

DTS-HD MA a HRA v sobě nesou klasické jádro DTS. HandBrake a některé ripovací programy umí to jádro zapsat i jako
samostatnou stopu, takže je v souboru dvakrát. Sloučení samostatnou kopii odebere; přehrávače, které DTS-HD neumí,
najdou jádro uvnitř DTS-HD.

1. **Párování** (stejné pravidlo jako HB Cluster): stejný jazyk; jádro 5.1 patří k DTS-HD 5.1 nebo 7.1, stereo DTS
   (komentář) nikdy k 5.1 / 7.1; každé DTS-HD dostane nejvýš jedno jádro. Při více možnostech rozhodne sousední stopa
   a stejný počet rámců.
2. **Důkaz** (jedno úplné čtení): každý rámec samostatného jádra musí být bit po bitu stejný jako jádro uvnitř DTS-HD
   (bitstream filtr FFmpeg `dca_core`), ve stejném pořadí a ve stejném čase (±3 ms: MKV ukládá celé milisekundy a každou
   stopu zaokrouhluje zvlášť; rámec DTS trvá 10,67 ms). Jádro smí být kratší. Lišit se smí
   jen na krajích: nejvýš 2 rámce navíc na samém začátku, 6 na samém konci (64 ms) a jiný obsah úplně posledního rámce (`last_differs`;
   od 0.35.0-dev.14) – konec stopy program, který soubor vytvořil, často ořízne nebo doplní. Jádro se stejným zvukem v jiném, stále stejně posunutém čase se ohlásí i s posunem
   (`core_shifted`), s posunem, který se po filmu mění po částech – třeba když v jedné ze stop chybí rámec –, i s částmi
   a jejich posuny (`core_segments`). Cokoli jiného nebo chyba čtení jádro odmítne.
2b. **Posunuté jádro** (`core_shifted`, `core_segments`): jediný návrh je **odebrat samostatné jádro**. DTS-HD se nikdy
   neposouvá: hraje dál jako dosud a přehrávač bez DTS-HD dostane jádro zevnitř DTS-HD, ve stejném čase jako DTS-HD.
   V DTS-HD smí chybět nejvýš 2 rámce jádra (21 ms), jinak je to `core_differs`. Odebrání vždy čeká na potvrzení
   (`--accept-shifted`; okenní aplikace: tlačítko u souboru) – do té doby soubor čeká (`waiting`) a nic se nezapíše.
   Když přehrávače teď začínají jádrem, aplikace upozorní, že se časování zvuku změní o ten posun. **Kontrolní stopa**
   je jen informace: jiná stopa téhož jazyka v souboru (AC-3, E-AC-3, TrueHD…, ne komentář ani popis; přednostně 5.1),
   proti které se DTS-HD i jádro změří na 16 místech po 20 s (kotvy měření níže). Nikdo neví, z čeho vznikla – AC-3
   vyrobené z jádra nebo z DTS-HD jen opakuje časování svého zdroje –, proto o ničem nerozhoduje; když hraje s jádrem
   a ne s DTS-HD, aplikace doporučí zkontrolovat synchronizaci filmu. Místa musí zopakovat posun známý z důkazu
   (±2 ms); její vlastní stálý posun (surové AC-3: +5,3 ms kodéru) se změří a odečte tam, kde jádro a DTS-HD souhlasí,
   jinde se toleruje do 6 ms.
3. **Sloučení** přes mkvmerge, jen ověřená jádra: když má soubor víc dvojic a projdou jen některé, ostatní jádra zůstanou
   (`skipped`). Všechno ostatní zůstane: obraz, ostatní zvuk, titulky, kapitoly, přílohy, globální tagy, názvy
   a příznaky stop. Pokud bylo výchozí stopou jádro, dostane příznak Default stopa DTS-HD.
4. **Kontrola** (jedno úplné čtení výsledku): každá ponechaná stopa rámec po rámci stejná jako v originálu (obraz po
   odstranění sad parametrů, které mkvmerge může přidat; do prvního snímku H.265 i SEI, které je bajt po bajtu v hlavičce stopy –
   tam ho nechává HandBrake; od 0.35.0-dev.15; časy zvuku a titulků se smí lišit zaokrouhlením do 5,5 ms,
   nikdy posunem celé stopy), kapitoly (jejich čísla se smí změnit, jen když je HandBrake očísloval 1, 2, 3…), přílohy, globální tagy, názvy a příznaky stop.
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

`dts verify`: `files[]` s `path`, `pairs`, `ok`, `error`, `proof[]`, `control[]` a `proposals[]`. `proof[]`: `hd`,
`core`, `ok`, `verdict` (`ok`, `core_shifted`, `core_segments`, `core_differs`), `matched`, `mismatched`,
`core_frames`, `hd_frames`, `lead_extra`, `trail_extra`, `interior_missing`, `hd_extra`, `found_pct` (% rámců jádra,
jejichž obsah je kdekoli v DTS-HD), `not_found` (počet ostatních), `shift_ms` (stálý posun, čas jádra − čas DTS-HD,
kladný = samostatné jádro hraje později; `null` = bez posunu nebo jiný zvuk), `segments` (`start`, `end` v s jádra,
`shift_ms`, `frames`) a `cover_pct`. `control[]` (u `core_shifted` / `core_segments`): `hd`, `core`, `lang`, `track`
(index nebo `null`), `codec`, `channels`, `finding` (`agrees_hd` – hraje s DTS-HD, `agrees_core` – hraje s jádrem,
`unclear`, `few_points`, `unreliable`, `no_track`), `bias_ms` / `bias_known` (vlastní posun kontrolní stopy),
`hd_ms` / `core_ms` (o kolik později stopa hraje než kontrolní stopa, po odečtení jejího posunu), `measured`, `agree`,
`places[]`, `seconds`. `proposals[]`: `action` (`remove_core`), `hd`, `core`, `lang`, `shift_ms`, `segments`,
`not_found`, `plays_core` (přehrávače teď začínají jádrem), `track`, `finding`.

`dts merge`: `scan_totals`, `totals` (`files`, `merged`, `partial`, `waiting`, `refused`, `errors`, `saved`)
a `results[]`: `path`, `status` (`merged` – i když se odebrala jen některá jádra –, `waiting` – odebrání posunutého
jádra čeká na potvrzení, nic se nezapsalo –, `nothing`, `refused`, `error`, `cancelled`), `reason`, `detail`,
`out_path`, `in_place`, `size_before`, `size_after`, `saved`, `pairs`, `proof`, `control`, `proposals` (čekající),
`applied` (provedené), `default_moved`, `skipped` (jádra, která v souboru zůstala: `hd`, `core`, `lang`, `reason`,
`shift_ms`, `segments`), `seconds`. Důvody: `no_pairs`, `probe_failed`, `ffmpeg_without_dca_core`, `output_exists`,
`no_space`, `read_error`, `core_differs`, `needs_confirmation`, `track_map_failed`, `mux_failed`,
`read_error_output`, `check_streams`, `check_packets`, `check_meta`, `check_chapters`, `check_tags`,
`check_attachments`, `source_changed`, `tool_failed`, `os_error`. Z Pythonu: `dts.merge_file(ctx, cesta,
accept_shifted=…)` – `True` = každé posunuté jádro, seznam = jen tyto návrhy (nové měření musí vyjít přesně stejně).

## Z Pythonu

```python
from trackforge_core import Ctx, Tools
from trackforge_core import dts, roles, sync
from trackforge_core.measure import Track

ctx = Ctx(tools=Tools.find(ffmpeg=r"C:\ffmpeg\bin\ffmpeg.exe"), cancel=lambda: stop_requested,
          progress=lambda x: print(f"{x:.0%}"), on_event=print)
tracks, result, duration = roles.analyze_file(ctx, "film.mkv")
dobry, dabing = Track("dobry.mkv", 1, 6, "eng"), Track("dabing.mkv", 1, 2, "cze")
sol = sync.solve_sync(ctx, dobry, dabing, dur_dobry, dur_dabing, sync.SolveOptions(mode="envelope"),
                      fps=(23.976, 25.0), added=[(Track("dabing.mkv", 2, 2, "slo"), None)])
report = dts.scan(ctx, ["/filmy"])
```

Zrušení vyvolá `trackforge_core.Cancelled` a zastaví běžící nástroj; selhání nástroje vyvolá `ToolError`.

### Skládání výsledného filmu (od 0.35.0-dev.6)

`trackforge_core.mux` vyrobí výsledné MKV ze seznamu stop v pořadí výstupu: stopy kvalitního souboru, stopy dabingu
(posunuté bezztrátově, nebo natažené na jiné tempo a převedené do AC-3 640 kb/s) a samostatné soubory (externí titulky
a zvuk). Na nic se neptá: jestli se ořízne konec (`overhang`, `can_trim`) a jestli se smí změnit tempo, rozhoduje volající.
V příkazové řádce zatím není.

```python
from trackforge_core import fallback, finish, mux
job = mux.Job(good="dobry.mkv", dub="dabing.mkv", out="film.mkv", video_ids=stopy_dobry["mkv_v"],
              tempo=sol.tempo, delay_ms=round(sol.delay * 1000), stretch=sol.drift >= 0.2,
              items=[mux.Item(mux.GOOD, "audio", stopy_dobry["audio"][0]),
                     mux.Item(mux.DUB, "audio", stopy_dabing["audio"][0], mux.Flags(default=False, name="Čeština")),
                     mux.Item(2, "subs", {"lang_raw": "cze"}, path="film.srt", delay_ms=0)])
sol.apply(job.items)      # vlastní posuny a opravené stopy dabingu (od 0.35.0-dev.9; opravuje repair.repair_added)
pridane = finish.ahead(ctx, job, finish.Finish(fallback="ac3_640"), tmp)    # nové stopy AC-3 se stanou stopami úlohy (od 0.36.0-dev.9)
mux.run(ctx, job)
fallback.add_tracks(ctx, "jiny.mkv", [fallback.Spec(t, "ac3", "448k", 6)], "jiny.mkv")   # hotový film; t: z fallback.candidates
```

- Zdroje se jen čtou. Výstup, který je zároveň vstupem, se odmítne (`output_is_source`).
- Výsledek vzniká vedle výstupu pod dočasným názvem a na místo se přesune až hotový; po chybě nebo zrušení nic nezbude
  a starší výsledek zůstane.
- Převedený zvuk (natažený dabing, záložní stopa) začíná v nule časové osy MKV: stopa, která začíná později, dostane
  ticho, co leží před nulou, se odřízne. Nová stopa proto nepotřebuje vlastní posun.
- Od 0.36.0-dev.9 se film zapisuje jen jednou: `finish.ahead` vyrobí nové stopy AC-3 ze souborů, ze kterých se film skládá, a dá je do úlohy, každou
  hned za její zdroj a s jeho posunem. Víc stop z jednoho souboru se převádí na jedno přečtení.
- Hotový soubor se dostane na své místo jedním krokem (`mux.replace_file`, od 0.35.1). Starší soubor se nikdy nemaže předem; když ho nejde
  nahradit (má ho otevřený jiný program), po zhruba 5 s přijde `mux.ReplaceError` (`code` `replace_failed`, je to `MuxError` i `OSError`)
  a zůstane, jak byl. `gap fix` a úpravy titulků to hlásí jako `reason` `replace_failed`.
- Chyby: `mux.MuxError` s kódem `output_is_source`, `no_output`, `stretch_failed`, `no_video`, `replace_failed`; u samostatného souboru
  `file_gone`, `file_empty`, `file_changed` (od 0.36.0-dev.9: nic se nevynechá potichu); selhání nástroje vyvolá
  `ToolError`. Události: `mux.stretch`, `mux.merge`, `fallback.encode`, `fallback.merge`.

### Ze dvou filmů jeden (od 0.36.0-dev.2)

Celou práci udělá `trackforge_core.dub`: `Pair.read(ctx, dobrý, dabing)`, `measure(ctx, pair, ref, add, keep, folder, way="auto")`
a `make(ctx, pair, items, state, out, options)`. Co vrátí `measure`, jsou obyčejná data (JSON), takže film jde vyrobit později nebo jiný
den. `way`: `quick` = jednotlivá místa (`solve`), `whole` = celé filmy (`map`), `auto` = nejdřív místa a celé filmy, jen když místa
dabing nepotvrdí.

**Dabing z jiného sestřihu** (od 0.36.0-dev.3, `trackforge_core.compose`, `assemble`). Části mapy se poskládají za sebe tam, kam patří;
co má dabing navíc, se vynechá.

- **Chybějící scény** dostanou originál z kvalitního filmu s hlasitostí dabingu (`fill="original"`), nebo ticho. Titulky k nim se vezmou
  z úplných titulků v jazyce dabingu jako vynucená stopa (`captions=True`).
- **Bez převodu:** AC-3 a E-AC-3 do 5.1 bez Atmosu v rychlosti filmu. Přesouvají se celé rámce (rámec je nejvýš 16 ms od svého místa)
  a zůstanou bit po bitu, jak byly; kousky originálu se převedou do stejného formátu.
- **Převod** do AC-3 640 kb/s: všechno ostatní a každý dabing v jiné rychlosti. Když má hudba v dabingu výšku originálu, výška se
  zachová; jinak se vrátí převzorkováním.
- **Titulky a kapitoly ze souboru s dabingem** jdou podle mapy taky, i PGS a VobSub, bez OCR.
- **Hotový film se změří znovu** na 24 místech proti originálu, který je v něm; část o víc než 60 ms vedle je chyba a film nevznikne.
  Co odkud je, říká `state["tracks"]` a log.

### `gap scan`, `gap fix` a začátek zvuku (od 0.35.0-dev.7)

Posun v kontejneru nechá díru: před prvním zvukem nejsou žádné pakety. Plex při převodu (DASH) drží jen posledních
5 segmentů, takže u díry několika sekund první segment zmizí dřív, než zvuk začne, a převod se spouští pořád dokola.
Začátek je čas **prvního paketu**; `start_time` z FFprobe u takové stopy hlásí 0.

`mux.run` vyplní každou díru nad 0,5 s (`mux.LIMIT_MS`), `gap fix` opraví hotové soubory:

| `method` | Stopy | Co se stane |
|---|---|---|
| `join` | AC-3, E-AC-3 bez Atmosu | tiché rámce stejného formátu před nezměněnou stopu, zbytek pod jeden rámec je posun; porovná se každý paket, jinak `encode` |
| `encode` | FLAC, PCM (porovnané vzorek po vzorku), AAC; MP3 a ostatní do AC-3 | převod s tichem na začátku |
| `keep` | DTS, DTS-HD, TrueHD, Atmos | stopa zůstane i s dírou, přidá se AC-3 640 kb/s od nuly, když jazyk AC-3 nemá |

`gap scan`: `totals` (`files`, `with_gap`, `with_lost`, `errors`), `files[]`: `path`, `size`, `error`, `gaps[]` (`idx`, `lang`,
`codec`, `profile`, `channels`, `title`, `first_ms`, `method`), `settled[]` (od 0.36.0: `idx` pozdních stop DTS, TrueHD a Atmos, vedle
kterých je AC-3 stejného jazyka, není co dělat) a `lost[]` – AC-3 vyrobené do 0.35.0-dev.5 ze stopy s dírou:
hraje o `shift_ms` dřív (`source` = stopa, ze které vzniklo, `places` = shoda po posunutí / tak, jak je).
`gap fix`: `totals` a `results[]`: `path`, `status` (`fixed`, `nothing`, `refused`, `error`), `reason`, `detail`, `out_path`,
`in_place`, `fixed[]`, `kept[]`, `added`, `seconds`. Než se výsledek uloží na místo, porovná se zbytek souboru paket po paketu.

Z Pythonu bez numpy (od 0.35.0-dev.12): `gap.starts(ctx, cesta)` a `gap.fix_file(ctx, cesta, in_place=True, check_lost=False)`.
`check_lost=False` vynechá hledání stop AC-3, které ztratily posun – jen to numpy potřebuje. S výchozím `True` bez numpy zůstane
soubor beze změny (`status` `error`, `reason` `needs_numpy`). `extra_name="…"` (od 0.35.0-dev.14) určí název přidané stopy AC-3; jinak se jmenuje
`Compatibility DD` se skutečným datovým tokem (640 kb/s, stereo a mono 256). Stačí FFmpeg, FFprobe a mkvmerge.

Od 0.35.0-dev.8 se film čte jednou pro kontrolu i všechny stopy `join`, jednou ho čte mkvmerge a jednou se čte výsledek
(`encode` a přidané AC-3 ho čtou znovu). Rozepsaný výsledek se jmenuje `_gap_tmp_….part`. Události: `gap.start`, `gap.read`, `gap.fill`,
`gap.merge`, `gap.check`, `gap.done`; `gap.join_failed` a `gap.copy_failed` jsou varování.

### Titulky (od 0.35.0-dev.10)

`trackforge_core.subs` pozná, co jsou titulkové stopy zač, a vytáhne forced titulky z PGS a VobSub (`filter_forced`), bez Javy.
`trackforge_core.subs_fix` upravuje hotový film; každá funkce vrací `Result` (`status` `nothing`, `unchanged`, `changed` nebo
`failed`, `reason`, `removed`, `added`) a v příkazové řádce není:

| Funkce | Co dělá |
|---|---|
| `ass_to_srt` | ASS / SSA → čisté SRT na stejné místo ve filmu; ASS, jehož SRT už film má, se jen odebere |
| `dedup` | odebere stopy jednoho jazyka se stejnými slovy (text), nebo se stejným počtem a velikostí paketů (obrázky) |
| `drop_empty` | odebere stopy beze slov nebo bez paketů |
| `add_forced` | přidá forced stopu vytaženou z českých PGS, když ji film nemá |

Film se nahradí jen novým souborem, který má přesně ty stopy, co mít má (`check_streams`). Stopa, která nejde přečíst, zůstane.
Události: `subs.duplicate`, `subs.unreadable`, `subs.empty`, `subs.full`, `subs.ass_found`, `subs.ass_failed`, `subs.ass_empty`,
`subs.ass_known`, `subs.ass_converted`, `subs.forced_found`, `subs.forced_try`, `subs.forced_unread`, `subs.forced_reader`,
`subs.forced_count`, `subs.forced_none`.

### Samostatné titulky srovnané s filmem (od 0.36.0-dev.3)

`trackforge_core.captions.fit_files(ctx, film, duration, tracks, files)` zjistí, jak do filmu patří titulky udělané pro jinou verzi:
posun (do 10 minut), jiná rychlost, scény, které chybějí nebo přebývají. SRT, ASS, WebVTT, MicroDVD, MPL2, TMPlayer, PGS a VobSub.
Řádky se porovnávají

1. s **titulky, které ve filmu jsou**, v kterémkoli jazyce. Stačí jejich časy a ty jsou v rejstříku souboru, takže i film o 80 GB zabere
   jen chvilku;
2. jinak s **hlasy ve zvuku** (celá stopa se jednou přečte).

Výsledek je `verified`, jen když řádky sedí zřetelně líp než tytéž řádky v opačném pořadí a když se skoro každá jejich skupina shodne na
svém místě. `captions.quality` pak řekne, jak jsou titulky dobré: řádky, které se nedají stihnout přečíst, místa bez překladu, reklamy;
z více souborů v jednom jazyce se použije nejlepší. `captions.by_hand` je srovná podle řádků, které ukázal člověk, `captions.write` vyrobí
kopii, která jde do filmu. Samotné soubory se nikdy nemění.

### Úklid, zvyklosti a tagy (od 0.35.0-dev.6)

`trackforge_core.clean` pracuje s jedním hotovým souborem a mění ho na místě; remux (odebrání nebo přeřazení stop) vzniká
vedle něj a na místo se přesune až hotový. Nic se nepřevádí. V příkazové řádce zatím není. S `out=` soubor zůstane, jak je, a výsledek jde tam – ale
jen když je co dělat (od 0.36.0-dev.9, stejně funkce `subs_fix` a `ocr.add`).

**Film, který má na disku ještě jiné jméno** (pevný odkaz, typicky seedovaný torrent), je jeden soubor: změna hlavičky by se projevila v obou jménech.
Od 0.36.0-dev.9 proto takový film před změnou hlavičky dostane vlastní kopii (`mux.own_file`) a druhé jméno zůstane, jak bylo.

| Funkce | Co dělá | Vrací |
|---|---|---|
| `clean(ctx, path, title, tags, attachments, default_flags, global_tags)` | název, tagy (viz [Tagy MKV](tags.md)), přílohy (fonty zůstanou u titulků ASS), obaly uložené jako video, příznaky Default | `Cleaned`; `error` = mkvpropedit selhal, hlavička zůstala |
| `apply_style(ctx, path, Style(order, names, clear_title, clear_default))` | pořadí zvuku podle jazyka a datového toku, názvy stop (`keep`, `drop`, `distinct`), příznaky Default | `Styled` |
| `check(ctx, path, expected_duration, expect_audio)` | může to být hotový film (jen hlavičky) | `Checked`: `ok`, `problem` = `missing`, `duration`, `no_video`, `no_audio` |
| `drop_tracks(ctx, path, video, audio, subs, out)` | odebere stopy (ID z mkvmerge), do `out` nebo na místě | cestu, `None` = není co odebrat |

**Všechny opravy jednoho filmu** dělá `finish.run(ctx, path, Finish(…))` na rozepsané kopii, `upkeep.run(ctx, film, kopie, Finish(…), dropped)`
u hotového filmu – kopii vytvoří až první krok, který něco mění, rovnou z filmu (`finish.run(…, source=film)`; když není co dělat, nezapíše se nic),
a než se vrátí, porovná se s filmem paket po paketu. Co se má udělat, jsou pole `Finish`: `ac3` = záložní stopy se
vším všudy (`codec`, `rate`, `rate2` pro stereo, `channels` nejvýš, `name`, `tracks` = vybrané stopy, nebo `None` = jazyky bez AC-3), `mark` =
opravit označení zvukových stop (`comment`, `ad`, `main`), `forced` = jazyky, ze kterých se vytáhnou vynucené titulky (`["*"]` = všechny), `text`, `ass`,
`empty`, `dedup`, `clean` s `clear_title`, `clean_tags`, `clean_attachments`, `clear_default`, `style`.

`trackforge_core.tags`: `read`, `write_global`, `result_tags(source_tags, audio, subs, filtered)` – globální tagy výsledku
z tagů kvalitního zdroje a nového stavu synchronizace (`Origin(changed, status)`). Tagy, které nejde přečíst, jsou `None`
a pak se nemění.

## Měření (od 0.35.0-dev.3)

**Přesné čtení.** Každý měřený úsek se čte na časové ose kontejneru, tak jak ji vidí `mkvmerge --sync`: FFmpeg skočí
o pár sekund dřív a přebytek se po dekódování odřízne (samotný skok může skončit o desítky ms vedle, v MKV bez videa
i o ~200 ms), počítá se se začátkem souboru (stopa s CodecDelay ho posune o −5,333 ms) a stopa, která začíná později,
dostane na začátek ticho (rozhoduje první paket, ne `start_time`). Začátky se čtou z JSON ffprobe; když z něj první
paket nevyjde, ffmpeg zkopíruje první paket s jeho původním časem (textový výstup ffprobe se mezi verzemi FFmpeg liší).

**Kotvy.** Ověření měří mnoho krátkých oken (20 s, jedno na 40 s filmu, 24 až 60) a počítají se jen místa
s jednoznačnou shodou: PSR (špička minus medián lomeno směrodatnou odchylkou korelace mimo ±0,3 s) 8 a víc; šum má
3–5. Každé místo porovná několik signálů po 200 hodnotách za sekundu a vyhraje ten nejjednoznačnější:

| Signál | Co | Kdy |
|---|---|---|
| `no_center` | všechny kanály kromě středového (dialogy) | 5.1 / 7.1 v obou souborech |
| `side` | L − R | stereo se stereofonním obsahem v obou souborech |
| `full` | všechny kanály | stejný jazyk, nebo když nic jiného není |
| `noise` | energie 1,5–3,9 kHz × spektrální plochost: smích, potlesk | vždy |

Od 0.36.0-dev.3 je tu ještě signál `bands`: nástupy energie ve 24 pásmech mezi 90 a 3800 Hz, každé pásmo vyrovnané v čase i proti
ostatním. Hudba a ruchy zůstanou vidět v pásmech, která řeč nezakrývá, takže jednoznačná místa dá i ohraná mono nahrávka z televize.

Když se průběhy vlny vítězného signálu shodují (stejná nahrávka, r ≥ 0,4, jedna zřetelná špička), místo se zpřesní na
zlomek milisekundy (`…+wave`). Když krátká okna najdou málo jednoznačných míst (mono sitcom s hudbou jen na začátku
a na konci), stejná místa se změří ještě okny po 60 s a počítá se jednoznačnější výsledek.

| Pravidlo | Projde, když |
|---|---|
| `anchors` (referenční dvojice) | aspoň 5 různých jednoznačných míst a víc, než vyplní společná hudba dvou dílů (viz níže), z nich 75 % do ±40 ms od jejich mediánu, v každé třetině filmu, medián do 0,5 s, žádný skok nad 120 ms (od 45 ms se hlásí), žádný drift nad 40 ms po filmu (špatné tempo); medián zpřesní posun |
| `anchors_added` (přidávaná stopa) | totéž s aspoň 3 místy ve 2 třetinách a mediánem do 80 ms (synchronizace už je známá) |
| `legacy` | 8 oken po 40 s, 80 / 120 ms, aspoň 75 % změřených bodů (jako do 0.35.0-dev.2) |

**Skok, nebo drift?** (od 0.36.0-dev.9) Místa se vysvětlí jedním skokem, úsekem uprostřed filmu, který leží jinde, nebo přímkou, a řekne se to, co je
vysvětlí nejlíp: malý skok už se nebere za špatné tempo. S `AUTO` (`trackforge_core.dub`) se ověřený dabing, jehož posun se někde změní aspoň o 60 ms, změří
po celém filmu, aby se srovnal i ten malý skok.

**Jiný díl stejného seriálu** má stejnou znělku, stejné předěly i stejnou hudbu na konci, často ve stejném čase. Od 0.36.0-dev.4 taková
místa referenční dvojici nestačí: okna, která slyší tentýž okamžik, se počítají jednou a musí jich být víc, než se vejde do 5 minut (nejvýš
do čtvrtiny filmu). To je 9 z 36 u dílu dlouhého 24 minut a 5 z 60 u dlouhého filmu. Když se filmy měří způsobem `AUTO`
(`trackforge_core.dub`), díl, kde sedí míň než polovina míst, se porovná celý.

**Rozhodnutí.** Stejné snímkování obou videí znamená žádný převod: 0. fáze se vynechá a zkouší se jen 1:1. Když
neprojde žádný kandidát tempa, návrhem zůstane 1:1 – nikdy jiné tempo. Převod snímkování, který 0. fáze našla, ale
nepotvrdila, zůstane návrhem, když ani radar nic neověří. Každá stopa přidávaná z dabingu se ověří, až projde
referenční dvojice; když některá nesedí, výsledek je `unverified`.

### Přidávaný dabing (od 0.35.0-dev.9)

Přímé měření přidávané stopy proti kvalitnímu filmu rozhoduje vždy, když říká něco jednoznačného. Teprve potom přijdou na řadu
další cesty:

1. **Jiný mix originálu.** Když má kvalitní film jiný mix, nemá s ním přidávaný dabing skoro nic společného. Dabing se pak měří proti
   referenční stopě svého souboru (pravidlo `anchors_own`: aspoň 6 jednoznačných míst ve všech třetinách filmu). O souborech už se
   ví, že k sobě sedí, takže dabing → originál z jeho souboru → kvalitní film. Dabing, který už tam plave nebo skáče, neprojde.
   Neprojde ani takový, u kterého se pár jednoznačných míst proti kvalitnímu filmu shodne na jiném posunu.
2. **Stejný posun po celém filmu.** Když se jednoznačná místa ve všech třetinách filmu shodují, patří posun k této jedné stopě
   (`extra`). Stopa se s ním změří znovu. Titulkům a ostatním stopám zůstane společný posun.
3. **Rozhodčí je obraz.** Když se referenční stopy obou souborů neshodují, porovná se obraz na 8 místech po 6 s (když to nestačí, na
   dalších 8): bez černých pruhů, náhledy 32×18 v šedi se srovnaným jasem a kontrastem. Aspoň 4 jednoznačná místa v obou půlkách
   filmu se musí shodnout na snímek přesně. Obraz říká jen to, jak k sobě sedí soubory; dabing se vždy měří ještě zvukem
   a přičte se mu i malý posun, který proti kvalitnímu filmu má (od 15 ms). Přes originál ze souboru s dabingem se k dobrému filmu
   dojde, jen když je originál tam, kde říká obraz: aspoň 3 jednoznačná místa, 60 % z nich do 150 ms (od 0.36.0-dev.9). Soubor,
   jehož zvuk je 0,3 s vedle vlastního obrazu, nic nedokazuje.

**Oprava bez převodu.** Dabing, který plave nebo skáče, jde opravit, když je v AC-3 nebo E-AC-3 bez Atmosu a nemění se mu tempo. Obě stopy
se jednou dekódují od začátku do konce a posun se změří v úsecích po 16 s každé 4 s. V tichých místech se pak vynechají celé rámce
(32 ms), nebo se vloží tiché; skok se srovná tam, kde nastal – místo se hledá
podle zvukových vln bez středového kanálu. Kde je slyšet jen řeč a na špatné straně by mohly být víc než 4 s, je úsek v `unsure`
a výsledek není ověřený. Všechny ostatní rámce zůstanou, jak byly. Hotová stopa se znovu
změří po celém filmu: aspoň 90 % míst do 40 ms, jinak se nepoužije. Skok nad 1 s je jiný sestřih: od 0.36.0-dev.3 se pak porovnají
celé filmy.

### Celé filmy (od 0.36.0-dev.3)

`trackforge_core.align` si obě stopy jednou poslechne od začátku do konce a z každého pásma si nechá 200 hodnot za sekundu. Dvouhodinový
film tak zabere asi 1 GB paměti a pár minut.

1. **Rychlost.** Okna po 41 s se hledají v celém dabingu v obvyklých rychlostech, a když nesedí žádná, v každé rychlosti mezi 0,90 a 1,11.
2. **Části.** Nalezené posuny se seřadí přes celý film: změna posunu něco stojí, takže jedna náhodná shoda část neudělá. Kde hudba a ruchy
   nic neříkají (scéna jen s dialogem), pomůže to, že v obou jazycích se mluví ve stejnou chvíli. Nejasná místa se prohlédnou ještě jednou
   zblízka, takže se najde i scéna dlouhá pár vteřin.
3. **Milisekundy.** Posun se měří každé 4 s po celé části; skoky od 15 ms jsou samostatné části, rovná šikmá čára opraví rychlost.
4. **Střihy.** Místo mezi dvěma částmi se najde podle zvuku, potom podle obrazu obou filmů (na snímek přesně) a posune se do ticha, když
   tam nějaké je. Když nestačí ani jedno, je místo v `unsure` a musí si ho poslechnout člověk.

Jiný film nebo jiný díl téhož seriálu má společnou nanejvýš hudbu a smích: když se našlo míň než 40 % filmu a neshodují se ani hlasy,
odmítne se.
