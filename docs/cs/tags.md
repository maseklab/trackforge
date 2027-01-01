# Tagy MKV – dohoda mezi HB Clusterem, TrackForge a přehledem knihovny

[← README](../../README.cs.md) · [English](../tags.md)

Globální tagy (platí pro celý film) nesou neutrální technické údaje: žádná jména lidí, počítačů ani názvy programů
kromě verze převodního softwaru. Čte je `ffprobe` jako tagy formátu:

```
ffprobe -v error -show_entries format_tags -of default=nw=1 film.mkv
```

## Co se zapisuje

| Tag | Kdo zapisuje | Hodnota |
|---|---|---|
| `ENCODING_PRESET` | HB Cluster | název presetu (u upravené úlohy s „(Modified)“) |
| `ENCODING_PRESET_VER` | HB Cluster | generace presetu (jen u presetů s verzí) |
| `ENCODING_PARAMS` | HB Cluster | povolené volby převodu, např. `encoder=x265_10bit; rf=19; preset=slow; …` |
| `ENCODING_SOFTWARE` | HB Cluster | např. `HandBrake 1.11.2` |
| `ENCODING_DATE` | HB Cluster | konec převodu, UTC, ISO 8601: `2026-12-08T12:20:00Z` |
| `AUDIO_SYNC_CHECK` | TrackForge | `verified` nebo `manual` |
| `AUDIO_SYNC_DATE` | TrackForge | kdy se dabing synchronizoval, stejný tvar jako `ENCODING_DATE` |
| `AUDIO_SYNC_METHOD` | TrackForge | jen když se ověřený dabing neměřil prostě proti kvalitnímu filmu (od 0.35.0-dev.9), viz níže |
| `SUB_SYNC_CHECK` | TrackForge | `verified` nebo `manual` |
| `SUB_SYNC_DATE` | TrackForge | kdy se titulky synchronizovaly, stejný tvar jako `ENCODING_DATE` |

- `verified` = synchronizaci potvrdilo kontrolní měření po celé délce filmu (záložka 1 i dávka; u opravného
  nástroje `tools/fix_dub_sync.py` kontrola kopie, kde všechny CZ stopy vyšly „sedí“).
- `manual` = posun nastavil nebo neověřený výsledek přijal člověk: ruční chirurg, externí soubor přidaný v náhledu,
  „přesto pokračovat“ po nepotvrzeném měření, optický režim v záložce 1, ruční oprava bez kontroly.
- `AUDIO_SYNC_METHOD` je jedno nebo víc z těchto slov oddělených čárkou: `dub_file` = ověřeno přes originál ze souboru s dabingem,
  protože kvalitní film má jiný mix; `offset` = dabing dostal vlastní posun; `picture` = jak k sobě soubory sedí, řekl obraz;
  `repaired` = vložené nebo vynechané rámce, aby dabing neplaval a neskákal; `parts` = dabing je z jiného sestřihu a složil se po
  částech (od 0.36.0-dev.3). Bez tagu se dabing měřil přímo.
- Titulky z horšího souboru dostanou stejný stav jako zvuk (posouvají se stejným posunem a tempem).
  Externí titulky jsou `manual`; od 0.36.0-dev.3 jsou `verified`, když se s filmem srovnaly samy a srovnání se potvrdilo.
- Když do filmu přijde dabing nebo titulky odjinud, dřívější `AUDIO_SYNC_*` / `SUB_SYNC_*` neplatí: nahradí je nový
  stav, a když ho nejde určit (dávka v optickém režimu bez měření), zmizí.

## Co TrackForge zachová a co vyhodí

- Globální tagy výsledku se berou **jen z kvalitního zdroje**, čtou se před muxem. Z horšího souboru (zdroje
  dabingu) se nepřevezme nic, ani jeho `AUDIO_SYNC_*`.
- Čistič (post-processing i záložka 6) ponechá globální tagy s předponou `ENCODING_`, `AUDIO_SYNC_`, `SUB_SYNC_`.
  Ostatní globální tagy (reklamy, názvy ripů, `ENCODER`, `TITLE` …), tagy kapitol, edic a příloh vyhodí.
- U stop zůstanou jen statistiky (`BPS`, `DURATION`, `NUMBER_OF_FRAMES`, `NUMBER_OF_BYTES`, `_STATISTICS_*`),
  podle nich MediaInfo ukazuje datový tok. Ostatní tagy stop čistič vyhodí.
- Když je čistič vypnutý, globální tagy kvalitního zdroje zůstanou všechny beze změny, přidá se jen stav synchronizace.
- Tagy se zapisují přes `mkvpropedit` (jen hlavička, bez remuxu). Když je nejde přečíst (chybí `mkvextract`),
  TrackForge tagy nemění vůbec, místo aby je slepě mazal.
- Co by čištění u konkrétního souboru zachovalo a co vyhodilo, ukáže bez zásahu do souboru
  `python tools\mkv_tags.py "Film.mkv"`.

## Pro přehled knihovny (Radarr)

- Názvy a hodnoty jsou stabilní, velkými písmeny, hodnoty stavu malými anglickými slovy.
- Všechna data jsou UTC ve tvaru `RRRR-MM-DDTHH:MM:SSZ`, takže se dají řadit i porovnávat jako text.
- Tagy přežijí remux přes `mkvmerge` i `ffmpeg -c copy` (ověřeno; `ffmpeg` jen navíc přidá vlastní `ENCODER`).
