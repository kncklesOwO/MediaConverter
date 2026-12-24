"""Takes the README screenshots with a generated clip and throwaway settings."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = tempfile.mkdtemp()
from media_converter import engine, win  # noqa: E402

win.prepare_process()
from media_converter.app import App  # noqa: E402

public = Path(os.environ["PUBLIC"])
clip = public / "Videos" / "Mountain hike.mp4"
subprocess.run([engine.require_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i",
                "testsrc2=size=1920x1080:rate=30:duration=40", "-f", "lavfi", "-i",
                "sine=sample_rate=48000:duration=40", "-ac", "2", "-c:v", "libx264", "-preset",
                "ultrafast", "-pix_fmt", "yuv420p", str(clip)], check=True)
out = Path(tempfile.mkdtemp(dir=public / "Downloads"))


def wait(app, seconds=0.0, until=None):
    end = time.monotonic() + (120 if until else seconds)
    while time.monotonic() < end and not (until and until()):
        app.update()
        time.sleep(0.01)


def shot(app, name, window=None):
    window = window or app
    window.attributes("-topmost", True)
    window.focus_force()
    wait(app, 0.6)
    x, y = window.winfo_rootx(), window.winfo_rooty()
    top = y - window.winfo_y()
    ImageGrab.grab((x + 1, y - top + 2, x + window.winfo_width() - 1,
                    y + window.winfo_height() - 1),  # leave out the desktop at the edges
                   all_screens=True).save(ROOT / "docs" / f"{name}.png")
    window.attributes("-topmost", False)


app = App()
app.folder.set(str(public / "Downloads" / "MediaConverter"))
app.open_path(str(clip))
wait(app, until=lambda: app.info)
shot(app, "audio")
app.format.set("mp4")
app.format_changed()
app.resolution.set("2160p (4K)")
app.refresh()
shot(app, "unavailable")
app.resolution.set("720p")
app.quality.set("Medium")
app.refresh()
shown = app.folder.get()
app.folder.set(str(out))
app.start()
app.folder.set(shown)
wait(app, until=lambda: str(app.bar["mode"]) == "determinate" and app.bar["value"] > 45)
shot(app, "converting")
wait(app, until=lambda: not app.task)
app.dark.set(True)
app.apply_theme()
shot(app, "dark")
app.format.set("mp3")
app.format_changed()
app.folder.set(str(out))
app.start()
wait(app, until=lambda: not app.task)
app.show_history()
app.dark.set(False)
app.apply_theme()
shot(app, "history", app.history_window)
app.history_window.destroy()
app.source.set("https://commons.wikimedia.org/wiki/File:Big_Buck_Bunny_4K.webm")
app.allowed.set(True)
app.load_source()
wait(app, until=lambda: app.info or app.status_error)
shot(app, "link")
app.destroy()
for file in out.iterdir():
    file.unlink()
out.rmdir()
clip.unlink()
