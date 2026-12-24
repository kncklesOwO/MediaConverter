"""Drives the real window. Needs a desktop session."""
import faulthandler
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from media_converter import engine, store
from media_converter.app import App


class Gui(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.enterContext(mock.patch.dict(os.environ, APPDATA=str(self.dir)))
        self.out = self.dir / "out"
        self.clip = self.dir / "a {b} c.mp4"
        subprocess.run([engine.require_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=1280x720:duration=30", "-f", "lavfi", "-i",
                        "sine=duration=30", "-preset", "ultrafast", str(self.clip)], check=True)
        self.app = None

    def tearDown(self):
        if self.app:
            self.app.destroy()

    def open(self):
        self.app = App()
        self.app.folder.set(str(self.out))
        return self.app

    def wait(self, until):
        """Run the event loop; return the longest time it was blocked."""
        worst, end, last = 0, time.monotonic() + 60, time.monotonic()
        while not until():
            self.app.update()
            now = time.monotonic()
            if now > end:
                faulthandler.dump_traceback(all_threads=True)
                self.fail(f"timed out; status: {self.app.status_label['text']!r}, "
                          f"workers: {self.app.workers}")
            worst, last = max(worst, now - last), now
            time.sleep(0.005)
        return worst

    def test_convert_and_remember(self):
        app = self.open()
        self.assertTrue(app.convert_button.instate(["disabled"]))
        app.open_path(str(self.clip))
        self.wait(lambda: app.info)
        app.format.set("mp4")
        app.format_changed()
        app.resolution.set("360p")
        app.refresh()
        app.convert_button.invoke()
        self.assertLess(self.wait(lambda: not app.task), 0.5, "the window froze")
        self.assertEqual([p.name for p in self.out.iterdir()], ["a {b} c.mp4"])
        app.show_history()
        self.assertEqual(len(app.tree.get_children()), 1)
        app.destroy()
        app = self.open()
        self.assertEqual((app.format.get(), app.resolution.get()), ("mp4", "360p"))
        self.assertEqual(app.history[0]["result"], "Done")

    def test_cancel(self):
        app = self.open()
        app.open_path(str(self.clip))
        self.wait(lambda: app.info)
        app.format.set("mkv")
        app.codec.set("H.265/HEVC")
        app.format_changed()
        app.convert_button.invoke()
        self.wait(lambda: 0 < app.bar["value"] < 90)
        app.cancel_button.invoke()
        start = time.monotonic()
        self.wait(lambda: not app.task)
        self.assertLess(time.monotonic() - start, 3)
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertEqual(app.history[0]["result"], "Cancelled")

    def test_settings_follow_format(self):
        app = self.open()
        expected = {"mp3": {"bitrate", "rate", "channels"}, "wav": {"rate", "channels"},
                    "flac": {"rate", "channels"}, "m4a": {"bitrate", "rate", "channels"},
                    "mp4": {"resolution", "quality", "codec"}}
        for fmt, keys in expected.items():
            app.format.set(fmt)
            app.format_changed()
            shown = {k for k, (_, combo) in app.combos.items() if combo.grid_info()}
            self.assertEqual(shown, keys, fmt)

    def test_link_loads_by_itself(self):
        app = self.open()
        info = engine.MediaInfo("Clip", duration=60, vcodec="unknown", acodec="unknown")
        with mock.patch.object(engine, "link_info", return_value=info) as link_info:
            for url in ("https://youtu.be/a", "https://youtu.be/ab"):  # still typing
                app.source.set(url)
            self.assertTrue(app.convert_button.instate(["disabled"]))
            self.wait(lambda: app.info)
        link_info.assert_called_once_with("https://youtu.be/ab")
        self.assertTrue(app.convert_button.instate(["!disabled"]))

    def test_drop(self):
        app = self.open()

        def drop(*paths):
            """Run the bound script the way tkdnd's generic::HandleDrop does."""
            app.tk.call("set", "paths", paths)
            app.tk.eval("uplevel #0 [string map [list %D [list [list {*}$paths]]] [bind . <<Drop>>]]")
        drop(str(self.clip), "C:/other.mp3")
        self.assertEqual(app.source.get(), "")
        self.assertTrue(app.status_error)
        drop(str(self.clip))
        self.assertEqual(app.source.get(), str(self.clip))
        self.wait(lambda: app.info)
        self.assertEqual(app.info.path, self.clip)

    def test_damaged_settings(self):
        folder = self.dir / "MediaConverter"
        folder.mkdir()
        for text in ("{broken", "[]", json.dumps({"format": 5, "bitrate": "x", "folder": 1,
                                                  "codec": [], "channels": {}, "resolution": []})):
            (folder / "settings.json").write_text(text)
            (folder / "history.json").write_text(text)
            app = self.open()
            self.assertEqual(app.format.get(), "mp3")
            app.destroy()
        self.app = None

    def test_default_folder(self):
        self.assertEqual(store.default_output().name, "MediaConverter")


if __name__ == "__main__":
    unittest.main()
