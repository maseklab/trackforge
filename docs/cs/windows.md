# Aplikace pro Windows

[English](../windows.md) · **Česky**

> **Vývojová verze.** Balíček [`windows-dev`](https://github.com/maseklab/trackforge/releases/tag/windows-dev) se mění s každou úpravou;
> stálá verze vyjde s vydáním 0.36.0.

Stejný TrackForge jako [v Dockeru](web.md) – dabing k filmům a seriálům, kontrola a opravy knihovny – jen běží přímo ve Windows. Má vlastní
okno a ikonu u hodin, po zavření okna fronta běží dál.

## Instalace

Otevřete *Příkazový řádek* (Start → napište `cmd`), vložte tento řádek a potvrďte Enter:

```bat
curl.exe -fsSL -o "%TEMP%\TrackForge.zip" https://github.com/maseklab/trackforge/releases/download/windows-dev/TrackForge-Windows.zip && (if not exist "%LOCALAPPDATA%\Programs" mkdir "%LOCALAPPDATA%\Programs") && tar.exe -xf "%TEMP%\TrackForge.zip" -C "%LOCALAPPDATA%\Programs" && start "" "%LOCALAPPDATA%\Programs\TrackForge\TrackForge.exe"
```

Nebo si stáhněte [`TrackForge-Windows.zip`](https://github.com/maseklab/trackforge/releases/tag/windows-dev), **celý ho rozbalte** (ne do
Program Files) a spusťte `TrackForge.exe`. Program není podepsaný, proto Windows u souboru staženého prohlížečem ukážou *Systém Windows ochránil
váš počítač* → *Další informace* → *Přesto spustit*. U řádku výše se to nestane.

První spuštění trvá pár minut a udělá všechno samo:

1. najde Python 3.10 nebo novější; když v počítači není, nainstaluje ho (jen pro vás, bez práv správce),
2. připraví si vlastní složku s knihovnami, ve vašem Pythonu nic nemění,
3. stáhne svou sadu FFmpeg a MKVToolNix a ověří její otisk,
4. zeptá se na jazyk, heslo (nepovinné) a složky s filmy.

Potřebujete Windows 10 nebo 11 (64 bitů) a asi 600 MB místa.

## Rychlá práce s jedním souborem

Film nemusí být v žádné knihovně. V *Nástrojích* a při přidávání dabingu otevře *Vybrat soubor* nebo *Vybrat složku* běžné okno Windows –
vezmete kterýkoli film v počítači, třeba právě vytvořený, ještě než ho přesunete na místo. Výsledek se uloží vedle něj, nebo ho přepíše,
když si to zvolíte. Do knihovny se takový film nepřidá a po přesunutí jinam ze seznamu sám zmizí.

Ještě rychleji to jde z Průzkumníka: zapněte *Nastavení → Aplikace → Otevřít v TrackForge z Průzkumníka* a film nebo složku otevřete pravým
tlačítkem myši (ve Windows 11 pod *Zobrazit další možnosti*). *Nástroje* hned ukážou, co se s ním dá udělat.

## Složky

Pro pravidelnou kontrolu filmů přidejte složky, i na NASu (`\\NAS\filmy`):

- **Knihovna** – tady hledá chyby a sem ukládá výsledky.
- **Složka s dabingem** – jiné verze filmů, třeba stažené. Jen z ní čte.

Přidají se v průvodci, v *Nastavení → Složky*, nebo rovnou při výběru filmu.

## Spouštění a přístup

V *Nastavení → Aplikace*:

- **Spouštět s Windows** – po přihlášení na pozadí, bez okna.
- **Přístup i z jiných zařízení doma** – jinak TrackForge odpovídá jen tomuhle počítači.
- **Port** – když je obsazený, vezme se nejbližší volný.

Dokud se něco zpracovává, počítač neusne. Po vypnutí uprostřed práce úloha příště pokračuje.

## Aktualizace

TrackForge se aktualizuje sám. Novou verzi stáhne na pozadí, ověří její otisk, zkusí ji spustit a vymění, až nic neběží a okno je zavřené, nebo
hned tlačítkem *Aktualizovat teď*. Kdyby se nová verze nespustila, vrátí se předchozí, i když se počítač uprostřed
vypnul. Nastavení a fronta se předtím zkopírují do `data\backup`. Vypnout to jde v *Nastavení → Aplikace*.

## Odinstalace

`Uninstall_TrackForge.bat` ve složce programu. Filmy zůstanou, na nastavení a frontu se zeptá.

**Kde co je:** program `%LOCALAPPDATA%\Programs\TrackForge` (nebo kam jste ho rozbalili), nastavení, protokoly a nástroje
`%LOCALAPPDATA%\TrackForge`. Když se TrackForge nespustí, příčina je v `%LOCALAPPDATA%\TrackForge\data\logs\start.txt`.
