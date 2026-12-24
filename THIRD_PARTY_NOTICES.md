# Third-party components

Media Converter's own code is under the MIT License. The Windows downloads also
contain the components below. Their full license texts are in the `licenses`
folder of the installed application.

| Component | Purpose | License |
| --- | --- | --- |
| [FFmpeg](https://ffmpeg.org) 9.1, with x264, x265, libvpx, LAME, Opus and others | Conversion | GPL v3 |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | Downloads | Unlicense |
| [tkinterdnd2](https://github.com/Eliav2/tkinterdnd2) and [tkdnd](https://github.com/petasis/tkdnd) | Drag and drop | MIT, tkdnd license |
| [certifi](https://github.com/certifi/python-certifi) | Root certificates | MPL 2.0 |
| [Python](https://www.python.org), including OpenSSL and others | Runtime | PSF License |
| [Tcl/Tk](https://www.tcl-lang.org) | Window toolkit | Tcl/Tk license |
| [PyInstaller](https://pyinstaller.org) bootloader | Packaging | GPL v2+ with an exception for packaged applications |

## FFmpeg

`ffmpeg.exe` and `ffprobe.exe` are the unmodified "essentials" build 9.1 from
[gyan.dev](https://www.gyan.dev/ffmpeg/builds/). It enables GPL components, so
these two programs are licensed under the **GNU GPL version 3**. Media Converter
starts them as separate programs and is not linked with them. You may replace
them with your own build in `_internal\ffmpeg`.

Source code:

- FFmpeg: commit [`74e4393595`](https://github.com/FFmpeg/FFmpeg/commit/74e4393595).
  A copy of this source is attached to every Media Converter release.
- Build configuration and the exact version of every included library:
  `licenses\FFmpeg-build-info.txt`.
- Included GPL libraries: [x264](https://code.videolan.org/videolan/x264),
  [x265](https://bitbucket.org/multicoreware/x265_git),
  [Xvid](https://labs.xvid.com/source/),
  [vid.stab](https://github.com/georgmartius/vid.stab),
  [Rubber Band](https://github.com/breakfastquay/rubberband).

If you cannot obtain any of these sources, open an issue in the Media Converter
repository.

H.264, H.265 and AAC may be covered by patents in some countries.
