# Web application (Docker)

**English** · [Česky](cs/web.md) · [the same for Windows](windows.md)

> **Development version.** The image `:dev` changes often; `:latest` appears with the release 0.36.0.

TrackForge as a container. It does two things: it **adds a dub and subtitles from another copy of a film**, and it **puts the films you
already have in order** – one change at a time in *Tools*, or the whole library at once.

## Dubbing

You choose a film with a good picture and a second file with the dub; for a series two folders (the episodes are paired by their names,
and where these say nothing, by their sound). Or you let TrackForge look for dubs itself. It reads both files and measures by itself how
they fit.

- **Tracks** – what the result takes from both files, in which order, with which names and flags. Subtitles or audio from a separate file
  can be added too.
- **Sync** – the offset and the difference in speed (PAL) with a graph of all measured places. A dub that drifts or jumps during the film
  is repaired without encoding when it is AC-3 or E-AC-3. What cannot be verified waits for you and is not made by itself.
- **Listening** – a few seconds of the result anywhere in the film: the picture of the good film and the sound of both. Places worth
  a check have a button of their own.
- **By hand** – find the same moment in both films frame by frame; two moments far apart also give the speed.
- **Result** – a new film (default), or the original replaced. The picture and the tracks of the good film are never encoded.

**A dub of another cut** (alpha). Most films are measured at single places of the film. When that is not enough – the dub comes from
television, from another version, or runs at an unusual speed – both films are read from the beginning to the end by themselves and every
scene is looked for in the dub. The page shows which parts the dub consists of; every place where two of them meet can be played and moved.
Where the dub has nothing, the original sound is heard with the loudness of the dub, and forced captions can be added there. The finished
film is measured once more.

**By the picture** (alpha). When the music and effects of both files have nothing in common – a recording with another mix, or a dub that
lost them –, the pictures of both films are compared from the beginning to the end. It does not matter when one of them is cut to 4:3, goes
after what happens, has a logo, noise, other bars or runs at another speed. Then the sound is looked for along the picture, because a
recording may have it earlier or later. When only the voices agree, the result waits for your ears. It takes longer: a 4K film on a small
NAS up to an hour, on a fast computer minutes.

**Subtitles from a separate file** (alpha). Subtitles downloaded for another version are fitted to the film by themselves: by the
subtitles that are in it, or by the voices. Of several files the best one is taken. The captions can be searched and watched over the film;
when the result could not be confirmed, find a sentence you will recognise and press *Now* when you hear it. Adverts are left out. A series
gets its subtitles from a folder at once.

**Episodes whose names say nothing** (alpha). When the files of a series are called `01.mkv` and the other ones `part-a.avi`, TrackForge
listens to pieces of every episode and finds the file it belongs to, also when two episodes are in one file or the dub runs at another
speed. It begins by itself when the names do not match at all; otherwise use *Pair … by sound* at the series.

**Find a dub** (alpha). The button *Find a dub* takes the films of the library that have no dub in your languages and looks for them in the
folders you choose: by name (also the original name next to the local one), year, episode and length. Files of the same year and length with
another name are compared by sound when you allow it. Nothing is made by itself – you choose from what was found, and the pairs are measured
like any others.

**Recordings** (`.ts`, `.m2ts`, `.mpg`). Their clock does not begin at zero and MKVToolNix lists their tracks in another order, so TrackForge
first writes such a file as an MKV – picture and sound stay as they are – and works with that. The same is done with an MP4 that was cut
without encoding. It needs as much free space on the disk with the data of TrackForge as the file takes, and it is deleted when the film is
made. The file itself is not changed.

**How good a dub sounds** (alpha) is measured along with the sync: how high the sound reaches, what is really in the channels and how much
noise there is – a file labelled as 5.1 may be a mono recording from a tape. When a film has several files with a dub, the better one is
marked.

Languages, order and names of tracks, the AC-3 fallback, the clean-up and the folder for finished films are in *Settings → Dubbing*.

## Tools

Every change has a card of its own. You choose **one film, a folder or the whole library**, set what is to be done, and the table shows what
would change in which film. Only then you send the films to the queue – as a new file, or over the original. Every tool remembers its choices.

| Tool | What can be chosen |
|---|---|
| **Subtitles: convert and tidy** | ASS to SRT (also without the fonts only ASS needed), subtitles stored twice, empty ones |
| **Forced captions from Blu-ray** | languages to be taken out into a track of their own |
| **Picture subtitles to text** (alpha) | languages |
| **Cleaning of MKV** | title, foreign tags, attachments and covers, default tracks – each separately |
| **Order and names of tracks** | as in *Settings → Dubbing* |
| **Commentaries and audio description** | which tracks to remove, or only to correct their labels |
| **Fallback sound AC-3** | for which tracks, AC-3 or E-AC-3, bit rate, stereo, name |
| **Spare DTS cores**, **Start of the sound** | the same as the *Library* does |
| **Check of files** | quick (the header and whether the file is complete), the whole film, or with the picture decoded as well |
| **Does the dub fit?** (alpha) | measuring the dubs of finished films |

The **check of files** only reads. The quick one recognises within a second a film that was not copied or downloaded to its end, so it can
go through the whole library. Reading the whole film finds a place where a piece of it is missing, a file that ends earlier than it should,
and broken sound – and says in which minute it is. A damaged film cannot be repaired, it has to be got again.

The cards under *Dubs and subtitles* open the page *Dubbing*; *Edit the tracks of a film* needs one film only, without a second file.

## Library

The check goes through the connected libraries and shows what was found in which film. Everything can be repaired at once, or only a part
of it; all repairs of a film are one job.

| Finding | What the repair does |
|---|---|
| **Dub out of its place** (alpha) | moves a dub that plays early or late, and mends one that drifts or jumps – AC-3 and E-AC-3 without encoding |
| **Start of the audio** | puts silence in front of a track that begins late – otherwise Plex does not start transcoding such a film |
| **Spare DTS core** | removes the copy of a core that is already inside DTS-HD, after a bit-exact proof; frees 0.5 to 4 GB. A shifted core waits for your decision |
| **Missing AC-3** | adds AC-3 (or E-AC-3) next to DTS, TrueHD or FLAC for a TV that cannot play them |
| **Commentary and audio description** | removes the tracks you choose; by listening it recognises them without a name as well |
| **Subtitles** | makes SRT from ASS, removes empty and duplicate tracks, takes forced captions out of Blu-ray subtitles |
| **Picture subtitles also as text** (alpha) | reads the subtitles of Blu-rays and DVDs and adds them as text (SRT); the pictures stay |
| **Clean-up** | title, advertising tags, attachments and pictures in the file |
| **Order and names** | order of languages, names of tracks and the default track as set in *Settings → Dubbing* |

Which findings mark a film as "to be repaired" is chosen in *Settings → Library*; the others are shown but do not disturb.

**Measuring dubs in finished films** (alpha) is started separately in the menu of the library, because parts of every film are read for it:
the dub is compared with the original next to it in the same file, by music and effects. Most films are done within half a minute; a film
where single places do not agree is read from the beginning to the end. The measuring can be stopped and goes on with the next film later.
When the result is not certain, the film opens in *Dubbing* with the places to be listened to and is not repaired by itself.

**Picture subtitles read as text** (alpha). Subtitles of Blu-rays and DVDs are pictures: many players do not show them and Plex converts the
whole film because of them. TrackForge reads them by itself – without Java, without the internet – in languages written in Latin letters, with
leaning letters, captions at the top of the picture and forced captions as a track of their own. The library shows every film that has the
subtitles of your languages only as pictures (*Settings → Library*; the finding has to be switched on there to mark films as "to be
repaired"). *Read and look* in the detail of a film only reads; the captions the program is not sure of are shown with their picture, can be
put right, and then added to the film. What was put right later takes the place of the first text. With *Settings → Dubbing → Picture subtitles
also as text* a film made on the page *Dubbing* gets them too. Reading takes minutes for a large film, because all of it is read once.

## Queue and look

The jobs run one after another and wait in *Queue*; they can be dragged there. The menu *Place in the queue* sends a film *Right now* –
what is running is paused and goes on by itself afterwards – *Next* or *Last*. The button in the header stops the taking of further jobs.
Five color themes (dark, light, OLED black, graphite, high contrast) are in *Settings → Appearance*; a single browser can have its own.

## Installation

1. Take [`docker-compose.yml`](../docker-compose.yml) and change the user, the time zone and the folders:

   ```yaml
   services:
     trackforge:
       image: ghcr.io/maseklab/trackforge:dev
       container_name: trackforge
       restart: unless-stopped
       stop_grace_period: 1m
       network_mode: host
       environment:
         - PUID=1000
         - PGID=1000
         - TZ=UTC
       volumes:
         - ./data:/data
         - /mnt/nas/movies:/media/Movies
         - /mnt/nas/tv:/media/TV
         - /mnt/nas/downloads:/sources/Downloads:ro
         - /var/run/docker.sock:/var/run/docker.sock   # optional: TrackForge updates itself
   ```

2. `docker compose up -d`, then open `http://<address>:8484`. A short guide asks for the language, a password and the languages of dubs.

**Libraries:** every folder under `/media` is one library. This is where problems are looked for and results are stored.
**Sources of dubs:** folders under `/sources` are offered only when files for a dub are chosen. Connect them with `:ro`; TrackForge
never writes there. When the films with a dub lie in the library itself, `/sources` is not needed.
TrackForge cannot open anything else.
**User:** `PUID` and `PGID` are the user and group the films belong to – run `id` on the server. On a Synology NAS the first user is
usually `1026` and the group `100`. Without them TrackForge runs as root; a repaired film keeps the owner and the rights of the original
either way.
**Platforms:** amd64 and arm64. FFmpeg and MKVToolNix are a part of the image, nothing is downloaded while it runs.
**Stopping:** jobs stop and go on after the next start. `stop_grace_period` lets a header that is just being written into a film be finished first.

| Variable | Meaning |
|---|---|
| `PUID`, `PGID` | user and group of the films |
| `TZ` | time zone, e.g. `Europe/Prague` |
| `TRACKFORGE_PORT` | port of the web, `8484` |
| `TRACKFORGE_ALLOWED_NAMES` | names the pages may be opened under without a password, e.g. `trackforge.example.org` (see [Sign-in](#sign-in)) |
| `TRACKFORGE_TEMP` | another folder for temporary files (the audio tracks of the film being repaired; otherwise `/data/temp`) |

## What is safe

- The result is a **new file** (`Film.dub.mkv`, `Film.fixed.mkv`). Replacing the original is your choice for each job.
- The file with the dub is never changed or deleted.
- Before the new file gets its name, or takes the place of the film, the picture and every other track are compared packet by packet.
- Unfinished files end with `.part`, so Plex does not add them to the library. When a job is stopped they are deleted.
- A job interrupted by an outage or a restart of the container goes on by itself; after the third failure it ends as an error.
- When a folder is not connected, its jobs wait.

## Sign-in

It is recommended, not required; the same as in HB Cluster. *Settings → Security* has the password, remembered devices, passkeys (over
HTTPS) and *no password at home*. Pages of other websites cannot control TrackForge even without a password.

**Without a password** the pages open only under an IP address, a name from your network (`nas`, `nas.local`) and the names you allow. A foreign
website could otherwise have its own name lead to your server and read the library in your browser. When you open TrackForge through a domain,
the page says so the first time: open it by its IP address and press *Allow* in *Settings → Security*. With a password the name does not matter.

**Other programs and AI agents** come with a key of their own, see [Programs and AI agents](agent.md).

**Forgotten password:** create an empty file `reset_admin_password` in the folder connected as `/data`. Within 10 seconds the sign-in is
switched off.

## Update

**By itself:** with the last line of the example above TrackForge downloads a newer version of its tag (`:latest` or `:dev`), tries it out
in a container of its own and exchanges itself when nothing is running and nobody has the pages open. *Settings → Application* shows what is
going on, has the button *Update now* (running jobs stop and go on in the new version) and the switch for automatic updates. When the new
version does not answer within two minutes, the previous one comes back, the page and the log say why, and it is not tried again that day.
The database is copied into `/data/backup` before every exchange (the last three copies stay).

**What the line means:** access to `/var/run/docker.sock` is access to the whole Docker of the server. TrackForge uses it only for its own
container, but have a password set, or leave the line out – the page then only says that there is a newer version.

**By hand:** `docker compose pull && docker compose up -d`, in Arcane or Portainer *Pull* and create the container again. Settings and jobs
stay in `/data`.
