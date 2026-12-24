"""Runs real conversions with the FFmpeg that the app would use."""
import functools
import http.server
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from media_converter import engine as e


def ffmpeg(*args):
    subprocess.run([e.require_tool("ffmpeg"), "-v", "error", "-y", *map(str, args)], check=True)


class Pure(unittest.TestCase):
    def test_never_upscales(self):
        cases = [((1920, 1080), "720p", (1280, 720), True),
                 ((1280, 720), "1080p", (1280, 720), False),
                 ((1080, 1920), "720p", (720, 1280), True),
                 ((1920, 800), "1080p", (1920, 800), True),
                 ((1920, 800), "720p", (1280, 534), True),
                 ((854, 480), "480p", (854, 480), True),
                 ((641, 361), "Original", (640, 360), True)]
        for size, res, expected, available in cases:
            with self.subTest(size=size, res=res):
                self.assertEqual(e.target_size(*size, res), (expected, available))

    def test_options_reject_bad_settings(self):
        o = e.Options("webm", 999, 5, "x", "x", "x", "H.264")
        self.assertEqual((o.bitrate, o.sample_rate, o.channels, o.resolution, o.quality, o.codec),
                         (192, 0, "Original", "Original", "High", "VP9"))
        self.assertEqual(e.Options("exe").format, "mp3")

    def test_names(self):
        self.assertEqual(e.safe_name("../a:b?"), "_a_b_")
        self.assertEqual(e.safe_name("NUL"), "_NUL")
        self.assertEqual(e.safe_name("..."), "media")

    def test_youtube_links(self):
        from yt_dlp.extractor.youtube import YoutubeIE, YoutubeTabIE
        for url in ("https://www.youtube.com/watch?v=QKSKxfSg2s0", "https://youtu.be/QKSKxfSg2s0",
                    "https://m.youtube.com/watch?v=QKSKxfSg2s0&list=PL1",
                    "https://www.youtube.com/shorts/QKSKxfSg2s0"):
            with self.subTest(url=url):
                pattern = e.check_url(url)
                name = next(ie.IE_NAME for ie in (YoutubeIE, YoutubeTabIE) if ie.suitable(url))
                self.assertRegex(name, f"^{pattern}$")

    def test_bad_urls(self):
        for url in ("file:///C:/Windows/win.ini", "ftp://x/y.mp4", "http://", "https://a b/x.mp4",
                    "--exec://calc"):
            with self.subTest(url=url), self.assertRaises(e.MediaError):
                e.check_url(url)


class Conversions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.video = cls.dir / "Clip ü & 100% 'test'.mp4"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25:duration=2",
               "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
               "-ac", "2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
               "-c:a", "aac", cls.video)
        cls.audio = cls.dir / "tone.wav"
        ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:sample_rate=96000:duration=2",
               "-c:a", "pcm_s24le", cls.audio)
        cls.info = e.probe(cls.video)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_convert(self, source, **options):
        out = Path(tempfile.mkdtemp(dir=self.dir))
        info = e.probe(source)
        seen = []
        path = e.convert(info, e.Options(**options), out, e.Task(), lambda f, _: seen.append(f))
        self.assertEqual([p.name for p in out.iterdir()], [path.name], "temporary file left behind")
        self.assertTrue(seen and all(0 <= f <= 1 for f in seen))
        result = e.probe(path)
        self.assertAlmostEqual(result.duration, info.duration, delta=0.2)
        return result

    def test_probe(self):
        i = self.info
        self.assertEqual((i.width, i.height, i.vcodec, i.acodec, i.sample_rate, i.channels),
                         (1280, 720, "h264", "aac", 48000, 2))

    def test_audio_formats(self):
        codecs = {"mp3": "mp3", "wav": "pcm_s16le", "flac": "flac", "m4a": "aac"}
        for fmt, codec in codecs.items():
            for rate in (0, *e.SAMPLE_RATES[fmt]):
                with self.subTest(fmt=fmt, rate=rate):
                    r = self.run_convert(self.video, format=fmt, sample_rate=rate, channels="Mono")
                    self.assertEqual((r.acodec, r.has_video, r.sample_rate, r.channels),
                                     (codec, False, rate or 48000, 1))

    def test_bitrates_and_estimate(self):
        for rate in e.BITRATES:
            with self.subTest(rate=rate):
                r = self.run_convert(self.video, format="mp3", bitrate=rate)
                expected = e.estimate_size(self.info, e.Options("mp3", rate))
                self.assertAlmostEqual(r.size / expected, 1, delta=0.1)

    def test_high_resolution_audio(self):
        self.assertEqual(self.run_convert(self.audio, format="wav").acodec, "pcm_s24le")
        r = self.run_convert(self.audio, format="flac")
        self.assertEqual((r.bits, r.sample_rate), (24, 96000))
        self.run_convert(self.audio, format="mp3")

    def test_video_formats_codecs_qualities(self):
        for fmt, codecs in e.CODECS.items():
            for codec in codecs:
                sizes = []
                for quality in e.QUALITIES:
                    with self.subTest(fmt=fmt, codec=codec, quality=quality):
                        r = self.run_convert(self.video, format=fmt, codec=codec,
                                             quality=quality, resolution="360p")
                        self.assertEqual((r.vcodec, r.width, r.height),
                                         (e._CODEC_IDS[codec], 640, 360))
                        self.assertEqual(r.acodec, "opus" if fmt == "webm" else "aac")
                        sizes.append(r.size)
                self.assertEqual(sizes, sorted(sizes, reverse=True))

    def test_best_quality_copies_and_never_upscales(self):
        opt = dict(format="mkv", quality="Best available", resolution="2160p (4K)")
        self.assertTrue(e.copies_video(self.info, e.Options(**opt)))
        self.assertIn("not available", e.advice(self.info, e.Options(**opt)))
        r = self.run_convert(self.video, **opt)
        self.assertEqual((r.width, r.height, r.vcodec), (1280, 720, "h264"))

    def test_awkward_sources(self):
        surround = self.dir / "surround.mkv"  # odd size, 5.1(side), rotated below
        ffmpeg("-f", "lavfi", "-i", "testsrc2=size=321x241:rate=10:duration=1",
               "-f", "lavfi", "-i", "anullsrc=channel_layout=5.1(side):sample_rate=48000",
               "-t", 1, "-c:v", "ffv1", "-c:a", "ac3", surround)
        for fmt in e.VIDEO_FORMATS + e.AUDIO_FORMATS:
            with self.subTest(fmt=fmt):
                self.run_convert(surround, format=fmt)
        rotated = self.dir / "rotated.mp4"
        ffmpeg("-display_rotation", 90, "-i", self.video, "-c", "copy", rotated)
        info = e.probe(rotated)
        self.assertEqual((info.width, info.height), (720, 1280))
        r = self.run_convert(rotated, format="mp4", resolution="480p")
        self.assertEqual((r.width, r.height), (480, 854))
        silent = self.dir / "silent.mp4"
        ffmpeg("-i", self.video, "-an", "-c", "copy", silent)
        self.assertEqual(self.run_convert(silent, format="webm").acodec, "")
        with self.assertRaises(e.MediaError):
            self.run_convert(silent, format="mp3")
        low = self.dir / "low.wav"
        ffmpeg("-f", "lavfi", "-i", "sine=sample_rate=8000:duration=1", low)
        self.assertEqual(self.run_convert(low, format="mp3", bitrate=320).sample_rate, 44100)

    def test_best_keeps_all_audio_tracks(self):
        source = self.dir / "two.mkv"
        ffmpeg("-i", self.video, "-i", self.audio, "-map", "0", "-map", "1", "-c", "copy", source)
        for fmt in e.VIDEO_FORMATS:
            with self.subTest(fmt=fmt):
                r = self.run_convert(source, format=fmt, quality="Best available")
                self.assertEqual(len(r.acodecs), 2)

    def test_errors(self):
        junk = self.dir / "junk.mp4"
        junk.write_bytes(b"not a video" * 100)
        empty = self.dir / "empty.mp3"
        empty.touch()
        for path in (junk, empty, self.dir / "missing.mp4", self.dir):
            with self.subTest(path=path.name), self.assertRaises(e.MediaError):
                e.probe(path)
        with self.assertRaises(e.MediaError):
            self.run_convert(self.audio, format="mp4")

    def test_does_not_overwrite(self):
        out = Path(tempfile.mkdtemp(dir=self.dir))
        names = [e.convert(e.probe(self.audio), e.Options("mp3"), out, e.Task()).name
                 for _ in range(3)]
        self.assertEqual(names, ["tone.mp3", "tone (1).mp3", "tone (2).mp3"])

    def test_cancel(self):
        long = self.dir / "long.mp4"
        ffmpeg("-stream_loop", 60, "-i", self.video, "-c", "copy", long)
        out = Path(tempfile.mkdtemp(dir=self.dir))
        task = e.Task()
        threading.Timer(1.0, task.cancel).start()
        with self.assertRaises(e.Cancelled):
            e.convert(e.probe(long), e.Options("mp4", codec="H.265/HEVC"), out, task)
        self.assertEqual(list(out.iterdir()), [])

    def test_download_retries_after_403(self):
        folder = Path(tempfile.mkdtemp(dir=self.dir))
        calls = []

        def extract(*args, **kwargs):
            calls.append(1)
            if len(calls) < 3:
                raise e.MediaError("The link could not be loaded: HTTP Error 403: Forbidden")
            (folder / "download.wav").write_bytes(self.audio.read_bytes())
            return {"title": "ok"}, ""
        with mock.patch.object(e, "_extract", extract), mock.patch.object(e.time, "sleep"):
            info = e.download("https://youtu.be/x", e.Options("mp3"), folder, e.Task())
        self.assertEqual((info.title, len(calls)), ("ok", 3))

    def test_direct_link(self):
        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args): pass
        (self.dir / "page.html").write_text('<video src="link.mp4"></video>')
        (self.dir / "link.mp4").write_bytes(self.video.read_bytes())
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Handler, directory=self.dir))
        server.handle_error = lambda *args: None  # yt-dlp hangs up after sniffing the file
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}/"
        try:
            self.assertEqual(e.link_info(base + "link.mp4").title, "link")
            out = Path(tempfile.mkdtemp(dir=self.dir))
            _, path = e.run_job(base + "link.mp4", e.Options("mp3"), out, e.Task())
            self.assertEqual((path.name, e.probe(path).acodec), ("link.mp3", "mp3"))
            for bad in ("page.html", "missing.mp4"):
                with self.subTest(bad=bad), self.assertRaises(e.MediaError):
                    e.link_info(base + bad)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
