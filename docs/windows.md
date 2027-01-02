# Application for Windows

**English** · [Česky](cs/windows.md)

> **Development version.** The package [`windows-dev`](https://github.com/maseklab/trackforge/releases/tag/windows-dev) changes with every
> change of the program; the stable one comes with the release 0.36.0.

The same TrackForge as [in Docker](web.md) – dubs for films and series, check and repairs of the library – only it runs directly in Windows.
It has its own window and an icon next to the clock; when the window is closed, the queue goes on.

## Installation

Open the *Command Prompt* (Start → type `cmd`), paste this line and press Enter:

```bat
curl.exe -fsSL -o "%TEMP%\TrackForge.zip" https://github.com/maseklab/trackforge/releases/download/windows-dev/TrackForge-Windows.zip && (if not exist "%LOCALAPPDATA%\Programs" mkdir "%LOCALAPPDATA%\Programs") && tar.exe -xf "%TEMP%\TrackForge.zip" -C "%LOCALAPPDATA%\Programs" && start "" "%LOCALAPPDATA%\Programs\TrackForge\TrackForge.exe"
```

Or download [`TrackForge-Windows.zip`](https://github.com/maseklab/trackforge/releases/tag/windows-dev), **extract all of it** (not into
Program Files) and start `TrackForge.exe`. The program is not signed, so for a file downloaded by a browser Windows shows *Windows protected your
PC* → *More info* → *Run anyway*. This does not happen with the line above.

The first start takes a few minutes and does everything by itself:

1. finds Python 3.10 or newer; when there is none, it installs it (only for you, without administrator rights),
2. prepares its own folder with libraries, nothing changes in your Python,
3. downloads its set of FFmpeg and MKVToolNix and verifies its checksum,
4. asks for the language, a password (optional) and the folders with films.

It needs Windows 10 or 11 (64-bit) and about 600 MB of space.

## Quick work with one file

A film does not have to be in any library. In *Tools* and when a dub is being added, *Choose a file* or *Choose a folder* opens the usual window
of Windows – you take any film on the computer, for example one you have just made, before you move it where it belongs. The result is saved
next to it, or overwrites it when you choose so. Such a film is not added to the library, and when it is moved it leaves the list by itself.

It is even quicker from Explorer: switch on *Settings → Application → Open in TrackForge from Explorer* and open a film or a folder with the
right mouse button (in Windows 11 under *Show more options*). *Tools* shows at once what can be done with it.

## Folders

For a regular check of your films add folders, also on a NAS (`\\NAS\films`):

- **Library** – here it looks for problems and saves the results.
- **Folder with dubs** – other copies of films, for example downloaded ones. It is only read.

They are added in the guide, in *Settings → Folders*, or right when a film is being chosen.

## Running and access

In *Settings → Application*:

- **Start with Windows** – in the background after you sign in, without a window.
- **Also for other devices at home** – otherwise TrackForge answers only to this computer.
- **Port** – when it is taken, the nearest free one is used.

While something is being made, the computer does not fall asleep. A job interrupted by a shutdown goes on next time.

## Updates

TrackForge updates itself. It downloads a new version in the background, verifies its checksum, tries it out and exchanges it when nothing is
running and the window is closed, or at once with the button *Update now*. If the new version does not start, the previous one comes back, also
when the computer was switched off in the middle of it. The settings and the queue are copied into `data\backup` before. Updates can be switched
off in *Settings → Application*.

## Uninstalling

`Uninstall_TrackForge.bat` in the folder of the program. Films stay; it asks about the settings and the queue.

**Where things are:** the program in `%LOCALAPPDATA%\Programs\TrackForge` (or where you extracted it), settings, logs and tools in
`%LOCALAPPDATA%\TrackForge`. When TrackForge does not start, the reason is in `%LOCALAPPDATA%\TrackForge\data\logs\start.txt`.
