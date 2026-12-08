# TrackForge – plán vývoje

Cíl: z ověřeného nástroje MKV Master Suite udělat samostatný projekt s jedním výpočetním jádrem a jedním
rozhraním ve dvou podobách (Windows aplikace, Docker kontejner). Později volitelně propojit s HB Clusterem.

## Zásady

- **Jedno jádro, víc rozhraní.** Výpočet (měření, rozhodnutí, skládání, úklid, kontrola, protokol) je samostatný
  balík v Pythonu bez okna. Okno, kontejner i HB Cluster volají totéž jádro, takže se výsledky nemůžou rozjet.
- **Jedno webové rozhraní.** FastAPI + Vue jako HB Cluster. Windows: exe, které spustí server a otevře ho ve
  vlastním okně (pywebview). Kontejner: stejné rozhraní na GHCR. Každou funkci tak stačí udělat jednou.
- **Zdroje se nikdy nemění.** Výsledek je vždy nový soubor. Zdroje můžou být seedované torrenty.
- **Žádný tichý špatný výsledek.** Co nejde ověřit, se označí ke kontrole nebo odmítne.
- **Testy se známou odpovědí.** Každá změna jádra se ověří na umělé sadě (`tests/synthetic`) a na referenční sadě
  skutečných filmů ověřených poslechem.

## Fáze

| Fáze | Obsah | Stav |
|---|---|---|
| 0 | Revize MKV Master Suite v35, opravená desktopová verze `legacy/TrackForge.py` (0.1.0-dev.1), umělá testovací sada | ✅ hotovo (viz `docs/revize-mkv-master-suite-v35.md`) |
| 1 | Založení projektu: složka, README, CLAUDE.md, licence, repozitář `maseklab/trackforge` (soukromý) | ⏳ repozitář zakládá autor |
| 2 | Vytažení jádra z legacy: měření, rozhodnutí, skládání bez Tkinteru, CLI, JSON protokol. Výsledky = `legacy/TrackForge.py` | ⬜ |
| 3 | Referenční sada skutečných filmů ověřených poslechem (oba soubory k dispozici) | ⬜ čeká na seznam od autora |
| 4 | Lepší jádro: míra jistoty i v radaru, natažení převzorkováním (přirozená výška hlasu u PAL), E-AC3/FLAC výstup, skládání po částech u rozdílných sestřihů | ⬜ |
| 5 | Webové rozhraní: jednotlivé filmy, graf měření, protokol, ukázky ke kontrole poslechem | ⬜ |
| 6 | Dávka pro seriály (párování dílů, souhrn stop) | ⬜ |
| 7 | Chirurg s porovnáním obrazu: oba filmy vedle sebe, posun po snímcích, kliknutím označit stejný moment | ⬜ |
| 8 | Synchronizace samostatných titulků (SRT/ASS) podle řeči, hledání titulků | ⬜ |
| 9 | Hledání zdrojů dabingu: zadaná složka, později Radarr/Prowlarr | ⬜ |
| 10 | Propojení s HB Clusterem (API nebo jádro jako úloha workeru) | ⬜ k zamyšlení |
| 11 | OCR obrázkových titulků (PGS / VobSub): rozpoznání SDH a komentářů podle textu, převod titulků do SRT | ⬜ přání autora |
| 12 | Rychlost: měření synchronizace po úsecích souběžně na všech jádrech (jako už analýza stop) | ⬜ |
| 13 | Přehled celé knihovny napojený na Radarr: čte globální tagy `ENCODING_*`, `AUDIO_SYNC_*`, `SUB_SYNC_*` (viz `docs/tagy.md`), ukáže filmy bez ověřeného dabingu, staré presety apod.; `check_dub_sync.py` bude umět stav zapsat i číst | ⬜ |
