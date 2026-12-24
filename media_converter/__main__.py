import sys


def self_test(log):
    """Used by the build to prove that the packaged app is complete: converts a
    generated clip to every format, loads yt-dlp and opens the window once."""
    import subprocess
    import tempfile
    import traceback
    from pathlib import Path
    from media_converter import engine
    from media_converter.app import App
    try:
        lines = [f"ffmpeg: {engine.require_tool('ffmpeg')}"]
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "clip.mkv"
            subprocess.run([engine.require_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=640x360:duration=1", "-f", "lavfi", "-i",
                            "sine=duration=1", "-c:v", "ffv1", str(clip)],
                           check=True, stdin=subprocess.DEVNULL, creationflags=engine.NO_WINDOW)
            for fmt in engine.AUDIO_FORMATS + engine.VIDEO_FORMATS:
                for codec in engine.CODECS.get(fmt, ("H.264",)):
                    _, out = engine.run_job(str(clip), engine.Options(fmt, codec=codec), tmp,
                                            engine.Task())
                    info = engine.probe(out)
                    lines.append(f"{fmt}: {info.vcodec} {info.acodec} {info.size} bytes")
        for extractor in ("generic", *set(engine.DOWNLOAD_HOSTS.values())):
            with engine._ydl(extractor) as ydl:
                assert ydl._ies, extractor
        lines.append("yt-dlp: ok")
        app = App()
        app.update()
        app.destroy()
        lines.append("window: ok\nPASS")
        code = 0
    except Exception:
        lines = [traceback.format_exc(), "FAIL"]
        code = 1
    Path(log).write_text("\n".join(lines), "utf-8")
    return code


def main():
    from media_converter import win
    win.prepare_process()
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        sys.exit(self_test(sys.argv[2]))
    from media_converter.app import App
    app = App()
    if len(sys.argv) == 2:  # "Open with", or a file dropped on the shortcut
        app.open_path(sys.argv[1])
    app.mainloop()


if __name__ == "__main__":
    main()
