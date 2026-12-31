# Web application (Docker)

**English** · [Česky](cs/web.md)

> **Development version.** The image `:dev` changes often; `:latest` appears with the release 0.36.0.

TrackForge as a container: it goes through the libraries you connect, shows what is wrong with finished films and repairs them.
For now it looks for two things:

- **Late start of the audio** – a track that begins only some seconds after the picture. The sync is right, but Plex cannot
  start transcoding such a film. The repair fills the start with silence.
- **Spare DTS core** – the same DTS core stored twice, as a separate track and inside DTS-HD. The repair removes the copy after
  a bit-exact proof and frees 0.5 to 4 GB per film. A core shifted in time waits for your decision.

## Installation

1. Take [`docker-compose.yml`](../docker-compose.yml) and change the user, the time zone and the folders:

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
         - TZ=UTC
       volumes:
         - ./data:/data
         - /mnt/nas/movies:/media/Movies
         - /mnt/nas/tv:/media/TV
   ```

2. `docker compose up -d`, then open `http://<address>:8484`. A short guide asks for the language and a password and starts the
   first check.

**Folders:** every folder under `/media` is one library. TrackForge cannot open anything else.
**User:** `PUID` and `PGID` are the user and group the films belong to – run `id` on the server. On a Synology NAS the first user is
usually `1026` and the group `100`. Without them TrackForge runs as root; a repaired film keeps the owner and the rights of the original
either way.
**Platforms:** amd64 and arm64. FFmpeg and MKVToolNix are a part of the image, nothing is downloaded while it runs.

| Variable | Meaning |
|---|---|
| `PUID`, `PGID` | user and group of the films |
| `TZ` | time zone, e.g. `Europe/Prague` |
| `TRACKFORGE_PORT` | port of the web, `8484` |
| `TRACKFORGE_TEMP` | another folder for temporary files (the audio tracks of the film being repaired; otherwise `/data/temp`) |

## What is safe

- The result is a **new file** next to the film (`Film.fixed.mkv`). Replacing the original is your choice for each job.
- Before the new file gets its name, or takes the place of the film, the picture and every other track are compared packet by packet.
- Unfinished files end with `.part`, so Plex does not add them to the library. When a job is stopped they are deleted.
- A job interrupted by an outage or a restart of the container goes on by itself; after the third failure it ends as an error.
- When a folder is not connected, its jobs wait.

## Sign-in

It is recommended, not required; the same as in HB Cluster. *Settings → Security* has the password, remembered devices, passkeys (over
HTTPS) and *no password at home*. Pages of other websites cannot control TrackForge even without a password.

**Forgotten password:** create an empty file `reset_admin_password` in the folder connected as `/data`. Within 10 seconds the sign-in is
switched off.

## Update

`docker compose pull && docker compose up -d`. Settings and jobs stay in `/data`.
