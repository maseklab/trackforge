# Webová aplikace (Docker)

[English](../web.md) · **Česky**

> **Vývojová verze.** Obraz `:dev` se často mění; `:latest` vznikne s vydáním 0.36.0.

TrackForge jako kontejner: projde knihovny, které připojíte, ukáže, co je na hotových filmech špatně, a opraví je. Zatím hledá dvě věci:

- **Začátek zvuku** – stopa, která začíná až pár sekund po obrazu. Synchronizace je v pořádku, ale Plex takový film při převodu
  nedokáže spustit. Oprava doplní na začátek ticho.
- **Jádro DTS navíc** – stejné jádro DTS uložené dvakrát, jako samostatná stopa a uvnitř DTS-HD. Oprava kopii odebere po důkazu, že je
  bit po bitu stejná, a uvolní 0,5 až 4 GB na film. Časově posunuté jádro čeká na vaše rozhodnutí.

## Instalace

1. Vezměte [`docker-compose.yml`](../../docker-compose.yml) a upravte uživatele, časové pásmo a složky:

   ```yaml
   services:
     trackforge:
       image: ghcr.io/maseklab/trackforge:dev
       container_name: trackforge
       restart: unless-stopped
       network_mode: host
       environment:
         - PUID=1000
         - PGID=1000
         - TZ=Europe/Prague
       volumes:
         - ./data:/data
         - /mnt/nas/filmy:/media/Filmy
         - /mnt/nas/serialy:/media/Seriály
   ```

2. `docker compose up -d` a otevřete `http://<adresa>:8484`. Krátký průvodce se zeptá na jazyk a heslo a spustí první prohledání.

**Složky:** každá složka pod `/media` je jedna knihovna. Nic jiného TrackForge otevřít nemůže.
**Uživatel:** `PUID` a `PGID` jsou uživatel a skupina, kterým filmy patří – na serveru spusťte `id`. Na Synology bývá první uživatel
`1026` a skupina `100`. Bez nich běží TrackForge jako root; opravený film má v obou případech stejného vlastníka a práva jako původní.
**Platformy:** amd64 a arm64. FFmpeg a MKVToolNix jsou součástí obrazu, za běhu se nic nestahuje.

| Proměnná | Význam |
|---|---|
| `PUID`, `PGID` | uživatel a skupina filmů |
| `TZ` | časové pásmo, třeba `Europe/Prague` |
| `TRACKFORGE_PORT` | port webu, `8484` |
| `TRACKFORGE_TEMP` | jiná složka pro dočasné soubory (zvukové stopy právě opravovaného filmu; jinak `/data/temp`) |

## Co je bezpečné

- Výsledek je **nový soubor** vedle filmu (`Film.opraveno.mkv`). Přepsat původní film je vaše volba u každé úlohy.
- Než nový soubor dostane svůj název nebo nahradí film, porovná se obraz a všechny ostatní stopy paket po paketu.
- Rozepsané soubory končí `.part`, takže je Plex nevezme do knihovny. Po zastavení úlohy se smažou.
- Úloha přerušená výpadkem nebo restartem kontejneru pokračuje sama; po třetím neúspěchu skončí chybou.
- Když složka není připojená, její úlohy počkají.

## Přihlášení

Je doporučené, ne povinné, stejně jako v HB Clusteru. V *Nastavení → Zabezpečení* je heslo, zapamatovaná zařízení, passkeys (přes HTTPS)
a *doma bez hesla*. Cizí webové stránky TrackForge neovládnou ani bez hesla.

**Zapomenuté heslo:** ve složce připojené jako `/data` vytvořte prázdný soubor `reset_admin_password`. Do 10 sekund se přihlášení vypne.

## Aktualizace

`docker compose pull && docker compose up -d`. Nastavení i úlohy zůstávají v `/data`.
