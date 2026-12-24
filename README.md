# Media Converter

A small, free Windows desktop app that converts audio and video files. It runs entirely on
your computer, needs no Python or browser, and collects no data.

![Media Converter](docs/audio.png)

## Features

- Converts local files by browsing, or by dragging them onto the window
- Audio: bitrate from 128 to 320 kbps, sample rate, stereo or mono
- Video: 360p to 4K, four quality levels, H.264, H.265/HEVC or VP9
- Never upscales, and tells you when a resolution is not available
- "Best available" copies the original video without quality loss when nothing has to change
- Real progress with remaining time and expected size, and cancellation at any point
- Never overwrites files: a second result becomes `name (1).mp3`
- Conversion history, remembered settings, notifications, light and dark mode
- Downloads from YouTube and other sources: just paste a link (see [Links](#links))

## Screenshots

| Converting | Dark mode |
| --- | --- |
| ![Converting a video](docs/converting.png) | ![Dark mode](docs/dark.png) |

| Resolution check | Links |
| --- | --- |
| ![Unavailable resolution](docs/unavailable.png) | ![Link input](docs/link.png) |

![History](docs/history.png)

## Supported formats

| Output | Codec | Settings |
| --- | --- | --- |
| MP3 | MP3 | Bitrate, sample rate, channels |
| WAV | PCM, 16 or 24 bit like the source | Sample rate, channels |
| FLAC | FLAC, 16 or 24 bit like the source | Sample rate, channels |
| M4A | AAC | Bitrate, sample rate, channels |
| MP4 | H.264 or H.265, AAC | Resolution, quality, codec |
| MKV | H.264, H.265 or VP9, AAC | Resolution, quality, codec |
| WEBM | VP9, Opus | Resolution, quality |

**Input:** almost everything FFmpeg can read, such as MP4, MKV, MOV, AVI, WMV, WEBM, MPG, MP3,
WAV, FLAC, M4A, OGG, OPUS and WMA. Files with copy protection (DRM) are not supported.

### Links

You can paste links from [YouTube](https://www.youtube.com), [Internet Archive](https://archive.org),
[Wikimedia Commons](https://commons.wikimedia.org) and [media.ccc.de](https://media.ccc.de), or
any link that points directly to an audio or video file. For playlists, the first video is used.
Private, age-restricted, members-only and DRM-protected videos and running live streams are not
supported.

YouTube's terms generally do not allow downloads without permission from YouTube or the rights
holder. You are responsible for how you use this feature.

## Download and install

Requires Windows 10 or 11, 64 bit.

1. Open the [latest release](../../releases/latest).
2. Download `MediaConverter-…-Setup.exe` and run it. Administrator rights are not needed.
3. Start **Media Converter** from the desktop or the Start Menu.

Prefer not to install? Download `MediaConverter-…-portable.zip`, extract it and start
`MyAudioConverter.exe`.

The files are not code-signed, so Windows SmartScreen may warn you about an unknown publisher.
Compare the checksum with `SHA256SUMS.txt` from the release if you want to be sure:

```powershell
Get-FileHash .\MediaConverter-1.1.0-Setup.exe
```

To uninstall, use Windows **Settings > Apps**. Your settings and history stay in
`%APPDATA%\MediaConverter`; delete that folder to remove them.

## Build from source

You need Windows and Python 3.12 or newer. The script downloads FFmpeg and Inno Setup with pinned
checksums, runs the tests, and writes the installer and portable zip to `dist`:

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

If your folder path is long, add `-WorkDir C:\mcbuild`. To run without packaging:

```powershell
pip install -r requirements.txt
python -m media_converter
```

This uses `vendor\ffmpeg` if you have run the build script, otherwise FFmpeg from your `PATH`.

| Path | Content |
| --- | --- |
| `media_converter/engine.py` | Probing, conversion and downloads |
| `media_converter/app.py` | The window |
| `media_converter/store.py`, `win.py` | Settings and history, Windows calls |
| `tests/` | Tests with real conversions and the real window |

GitHub Actions runs the same script on every push. A tag such as `v1.0.0` also prepares a draft
release.

## Known limitations

- One file at a time
- Subtitles, chapters of some formats and cover art are not carried over
- HDR video looks pale when converted to H.264; use H.265 or VP9 instead
- Encoding uses the processor, not the graphics card, so 4K video takes a while
- YouTube changes often. If downloads stop working, a newer version of the app is needed
- The app does not update itself

## Licenses

Media Converter is released under the [MIT License](LICENSE).

The downloads include **FFmpeg**, which is licensed under the **GNU GPL version 3** in this build.
It is an unmodified, separate program that Media Converter starts; its source code is attached to
each release. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for details and all other
components.

## Copyright and usage

Only convert or download media that you own, that is freely licensed, or that you have permission
to use. Respect copyright law and the terms of each website. Media Converter does not remove DRM or
bypass access restrictions, and its authors are not responsible for how it is used.
