"""Probing, command building, conversion and downloading. No GUI code in here."""
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

import certifi

AUDIO_FORMATS = ("mp3", "wav", "flac", "m4a")
VIDEO_FORMATS = ("mp4", "mkv", "webm")
BITRATES = (128, 192, 256, 320)
LOSSY_AUDIO = ("mp3", "m4a")
# MP3 below 32 kHz cannot reach 320 kbps, so those rates are not offered for it.
SAMPLE_RATES = {
    "mp3": (32000, 44100, 48000),
    "m4a": (22050, 32000, 44100, 48000, 96000),
    "wav": (22050, 32000, 44100, 48000, 96000, 192000),
    "flac": (22050, 32000, 44100, 48000, 96000, 192000),
}
CHANNELS = {"Original": 0, "Stereo": 2, "Mono": 1}
RESOLUTIONS = {"Original": 0, "360p": 360, "480p": 480, "720p": 720,
               "1080p": 1080, "1440p": 1440, "2160p (4K)": 2160}
QUALITIES = ("Best available", "High", "Medium", "Low")
CODECS = {"mp4": ("H.264", "H.265/HEVC"),
          "mkv": ("H.264", "H.265/HEVC", "VP9"),
          "webm": ("VP9",)}
_CODEC_IDS = {"H.264": "h264", "H.265/HEVC": "hevc", "VP9": "vp9"}
_CRF = {"H.264": (16, 19, 23, 28), "H.265/HEVC": (18, 21, 26, 31), "VP9": (18, 25, 33, 42)}
_AUDIO_COPY = {"mp4": {"aac", "mp3", "ac3", "eac3"},
               "mkv": {"aac", "mp3", "ac3", "eac3", "opus", "vorbis", "flac", "dts"},
               "webm": {"opus", "vorbis"}}

# Host -> yt-dlp extractor (regex). Any other link has to point straight at an
# audio/video file.
DOWNLOAD_HOSTS = {
    **dict.fromkeys(("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
                     "youtu.be"), r"youtube(:tab)?"),
    "archive.org": r"archive\.org",
    "www.archive.org": r"archive\.org",
    "commons.wikimedia.org": r"wikimedia\.org",
    "media.ccc.de": r"media\.ccc\.de",
    "www.media.ccc.de": r"media\.ccc\.de",
}
MEDIA_EXTENSIONS = {
    ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wma", ".aiff",
    ".aif", ".ac3", ".mka", ".mp4", ".m4v", ".mkv", ".webm", ".mov", ".avi", ".wmv",
    ".flv", ".mpg", ".mpeg", ".ts", ".m2ts", ".mts", ".3gp", ".ogv", ".vob"}

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOW_PRIORITY = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
TEMP_PREFIX = "MediaConverter-"


class MediaError(Exception):
    """An error whose text is meant for the user."""


class Cancelled(Exception):
    pass


class Task:
    """Handle that lets the GUI thread stop whatever the worker is doing."""

    def __init__(self):
        self.cancelled = False
        self.proc = None

    def cancel(self):
        self.cancelled = True
        if self.proc and self.proc.poll() is None:
            self.proc.kill()

    def check(self):
        if self.cancelled:
            raise Cancelled


@dataclass
class MediaInfo:
    title: str
    duration: float = 0.0
    size: int = 0
    width: int = 0  # as displayed, i.e. after applying the rotation flag
    height: int = 0
    vcodec: str = ""
    acodec: str = ""  # first audio track; the audio fields below describe it too
    acodecs: tuple = ()  # all audio tracks
    sample_rate: int = 0
    channels: int = 0
    bits: int = 0
    pix_fmt: str = ""
    hdr: bool = False
    path: Path | None = None
    note: str = ""

    @property
    def has_video(self):
        return bool(self.vcodec)


@dataclass
class Options:
    format: str = "mp3"
    bitrate: int = 192
    sample_rate: int = 0  # 0 = same as source
    channels: str = "Original"
    resolution: str = "Original"
    quality: str = "High"
    codec: str = "H.264"

    def __post_init__(self):
        """Replace anything that does not fit the format, so a stale or edited
        settings file can never produce an invalid ffmpeg command."""
        if self.format not in AUDIO_FORMATS + VIDEO_FORMATS:
            self.format = "mp3"
        if self.bitrate not in BITRATES:
            self.bitrate = 192
        if self.sample_rate not in SAMPLE_RATES.get(self.format, ()):
            self.sample_rate = 0
        if self.channels not in tuple(CHANNELS):
            self.channels = "Original"
        if self.resolution not in tuple(RESOLUTIONS):
            self.resolution = "Original"
        if self.quality not in QUALITIES:
            self.quality = "High"
        codecs = CODECS.get(self.format, tuple(_CODEC_IDS))
        if self.codec not in codecs:
            self.codec = codecs[0]

    @property
    def is_video(self):
        return self.format in VIDEO_FORMATS


# --- tools -----------------------------------------------------------------

def find_tool(name):
    """Bundled copy first, then vendor/ in a source checkout, then PATH."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    for folder in (root / "ffmpeg", root / "vendor" / "ffmpeg"):
        if (folder / f"{name}.exe").is_file():
            return str(folder / f"{name}.exe")
    return shutil.which(name)


def require_tool(name):
    tool = find_tool(name)
    if not tool:
        raise MediaError(f"{name} was not found. Reinstall Media Converter, or install "
                         "FFmpeg and add it to PATH.")
    return tool


# --- probing ---------------------------------------------------------------

def _num(value, kind=float):
    try:
        return kind(value)
    except (TypeError, ValueError):
        return kind(0)


def probe(path):
    path = Path(path)
    if not path.is_file():
        raise MediaError(f"File not found: {path}")
    if path.stat().st_size == 0:
        raise MediaError("This file is empty.")
    try:
        result = subprocess.run(
            [require_tool("ffprobe"), "-v", "error", "-protocol_whitelist", "file",
             "-of", "json", "-show_format", "-show_streams", str(path.resolve())],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=60, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise MediaError("Reading this file took too long.") from None
    data = json.loads(result.stdout.decode("utf-8", "replace") or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    tracks = [s for s in streams if s.get("codec_type") == "audio"]
    audio = tracks[0] if tracks else None
    duration = _num(data.get("format", {}).get("duration")) or max(
        (_num(s.get("duration")) for s in streams), default=0.0)
    if not audio and not (video and duration):
        raise MediaError("This is not a supported audio or video file, or it is damaged.")

    info = MediaInfo(title=path.stem, path=path, size=path.stat().st_size, duration=duration)
    if video:
        info.vcodec = video.get("codec_name", "unknown")
        info.width, info.height = video.get("width", 0), video.get("height", 0)
        info.pix_fmt = video.get("pix_fmt", "")
        info.hdr = video.get("color_transfer") in ("smpte2084", "arib-std-b67")
        rotation = next((_num(d["rotation"]) for d in video.get("side_data_list", [])
                         if "rotation" in d), 0)
        if round(abs(rotation)) % 180 == 90:
            info.width, info.height = info.height, info.width
    if audio:
        info.acodec = audio.get("codec_name", "unknown")
        info.acodecs = tuple(s.get("codec_name", "unknown") for s in tracks)
        info.sample_rate = _num(audio.get("sample_rate"), int)
        info.channels = audio.get("channels", 0)
        info.bits = _num(audio.get("bits_per_raw_sample"), int) or audio.get("bits_per_sample", 0)
    return info


# --- planning --------------------------------------------------------------

def target_size(width, height, resolution):
    """Return ((w, h), available). Never larger than the source.

    A preset is a 16:9 box in the orientation of the source, so a 1920x800 film
    counts as 1080p and a 1080x1920 phone clip does too."""
    wanted = RESOLUTIONS[resolution]
    long, short = max(width, height), min(width, height)
    scale = min(wanted * 16 / 9 / long, wanted / short) if wanted and short else 1
    # A hair of tolerance, so 854x480 still counts as 480p.
    available = scale <= 1.01
    scale = min(scale, 1)
    if scale > 0.99:
        scale = 1
    # 4:2:0 video needs even dimensions.
    even = tuple(max(2, 2 * (side // 2 if scale == 1 else round(side * scale / 2)))
                 for side in (width, height))
    return even, available


def copies_video(info, opt):
    """"Best available" keeps the original stream when nothing has to change."""
    return (opt.quality == "Best available" and info.vcodec == _CODEC_IDS[opt.codec]
            and target_size(info.width, info.height, opt.resolution)[0]
            == (info.width, info.height))


def build_args(info, opt):
    """ffmpeg output arguments for one conversion."""
    if not opt.is_video:
        if not info.acodec:
            raise MediaError("This file has no audio track.")
        args = ["-map", "0:a:0", "-vn", "-sn", "-dn"]
        hires = info.bits > 16
        if opt.format == "mp3":
            args += ["-c:a", "libmp3lame", "-b:a", f"{opt.bitrate}k", "-id3v2_version", "3"]
        elif opt.format == "m4a":
            args += ["-c:a", "aac", "-b:a", f"{opt.bitrate}k", "-movflags", "+faststart"]
        elif opt.format == "wav":
            args += ["-c:a", "pcm_s24le" if hires else "pcm_s16le", "-rf64", "auto"]
        else:
            args += ["-c:a", "flac", "-sample_fmt", "s32" if hires else "s16"]
        rate = opt.sample_rate
        if not rate and opt.format == "mp3" and 0 < info.sample_rate < 32000:
            rate = 44100
        if rate:
            args += ["-ar", str(rate)]
        if CHANNELS[opt.channels]:
            args += ["-ac", str(CHANNELS[opt.channels])]
        return args

    if not info.has_video:
        raise MediaError("This file has no video track. Choose an audio format instead.")
    args = ["-map", "0:V:0", "-map", "0:a?", "-sn", "-dn"]
    best = opt.quality == "Best available"
    if copies_video(info, opt):
        args += ["-c:v", "copy"]
    else:
        size, _ = target_size(info.width, info.height, opt.resolution)
        if size != (info.width, info.height):
            args += ["-vf", f"scale={size[0]}:{size[1]}:flags=lanczos"]
        crf = str(_CRF[opt.codec][QUALITIES.index(opt.quality)])
        ten_bit = opt.codec != "H.264" and "10" in info.pix_fmt
        args += {"H.264": ["-c:v", "libx264", "-preset", "medium"],
                 "H.265/HEVC": ["-c:v", "libx265", "-preset", "fast", "-x265-params",
                                "log-level=error"],
                 "VP9": ["-c:v", "libvpx-vp9", "-b:v", "0", "-row-mt", "1",
                         "-deadline", "good", "-cpu-used", "4"]}[opt.codec]
        args += ["-crf", crf, "-pix_fmt", "yuv420p10le" if ten_bit else "yuv420p"]
    if opt.format == "mp4":
        args += ["-movflags", "+faststart"]
        if opt.codec == "H.265/HEVC":
            args += ["-tag:v", "hvc1"]
    if best and info.acodecs and _AUDIO_COPY[opt.format].issuperset(info.acodecs):
        args += ["-c:a", "copy"]
    elif opt.format == "webm":
        args += ["-c:a", "libopus", "-b:a", "160k"] + (
            [] if info.channels <= 2 and len(info.acodecs) <= 1 else ["-ac", "2"])
    else:
        args += ["-c:a", "aac", "-b:a", "192k" if info.channels <= 2 else "384k"]
    return args


def estimate_size(info, opt):
    """Bytes, or None when it depends on the content."""
    if not info.duration:
        return None
    if opt.is_video:
        return info.size or None if info.has_video and copies_video(info, opt) else None
    if opt.format in LOSSY_AUDIO:
        return int(info.duration * opt.bitrate * 125)
    rate = opt.sample_rate or info.sample_rate
    channels = CHANNELS[opt.channels] or info.channels
    if not rate or not channels:
        return None
    pcm = info.duration * rate * channels * (3 if info.bits > 16 else 2)
    return int(pcm if opt.format == "wav" else pcm * 0.6)  # FLAC: typical ratio


def advice(info, opt):
    """Things the user should know before converting, or an empty string."""
    if not opt.is_video:
        return "" if info.acodec else "This file has no audio track."
    if not info.has_video:
        return "This file has no video track. Choose an audio format instead."
    if info.width and not target_size(info.width, info.height, opt.resolution)[1]:
        return (f"{opt.resolution} is not available: the source is only "
                f"{info.width}×{info.height}. The original resolution will be used.")
    if info.hdr and opt.codec == "H.264":
        return "The source is HDR. Choose H.265 or VP9 to keep correct colors."
    if info.path and copies_video(info, opt):
        return "The video already matches these settings and will be copied without quality loss."
    return ""


def safe_name(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")[:150].rstrip(" .") or "media"
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        name = "_" + name
    return name


def free_path(folder, stem, ext):
    path = Path(folder) / f"{stem}.{ext}"
    n = 1
    while path.exists():
        path = Path(folder) / f"{stem} ({n}).{ext}"
        n += 1
    return path


# --- converting ------------------------------------------------------------

def _explain(lines):
    text = "\n".join(lines)
    for pattern, message in (
            ("No space left", "The disk is full. Free up some space or choose another folder."),
            ("Permission denied", "Windows denied access to the file or output folder."),
            ("Invalid data found", "The file is damaged or not a supported media format.")):
        if pattern in text:
            return message
    return "FFmpeg could not convert this file.\n" + "\n".join(lines[-3:])


def convert(info, opt, out_dir, task, on_progress=lambda fraction, projected: None):
    """Convert info.path and return the new file. on_progress gets a fraction
    (None if the duration is unknown) and the projected output size."""
    args = build_args(info, opt)
    ffmpeg = require_tool("ffmpeg")
    out_dir = Path(out_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        needed = estimate_size(info, opt)
        if needed and shutil.disk_usage(out_dir).free < needed:
            raise MediaError("Not enough free disk space in the output folder.")
    except OSError as e:
        raise MediaError(f"The output folder cannot be used: {e.strerror or e}") from None
    # Work on a temporary name, so a half-written file is never mistaken for a result.
    part = out_dir / f".{uuid.uuid4().hex}.part.{opt.format}"
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-v", "error", "-nostats",
           "-progress", "pipe:1", "-protocol_whitelist", "file",
           "-i", str(info.path.resolve()), *args, str(part.resolve())]
    errors = []
    try:
        task.check()
        with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                              creationflags=NO_WINDOW | LOW_PRIORITY) as proc:
            task.proc = proc
            if task.cancelled:  # cancel() may have run just before proc was set
                proc.kill()
            written = 0
            for line in proc.stdout:
                key, sep, value = line.strip().partition("=")
                if key == "total_size":
                    written = _num(value, int)
                elif key == "out_time_us":
                    done = _num(value) / 1e6
                    fraction = min(done / info.duration, 1.0) if info.duration else None
                    projected = int(written / fraction) if fraction and fraction > 0.03 else None
                    on_progress(fraction, projected)
                elif not (sep and re.fullmatch(r"[a-z0-9_]+", key)) and line.strip():
                    errors = (errors + [line.strip()])[-20:]
        task.check()
        if proc.returncode or not part.is_file() or not part.stat().st_size:
            raise MediaError(_explain(errors))
        stem = safe_name(info.title)
        while True:
            final = free_path(out_dir, stem, opt.format)
            try:
                part.rename(final)  # on Windows this refuses to overwrite
                return final
            except FileExistsError:
                continue
    except OSError as e:
        raise MediaError(f"The file could not be written: {e.strerror or e}") from None
    finally:
        task.proc = None
        part.unlink(missing_ok=True)


# --- downloading -----------------------------------------------------------

def is_url(text):
    return bool(re.match(r"(?i)[a-z][a-z0-9+.-]+://", text.strip()))


def check_url(url):
    """Return the yt-dlp extractor allowed for this URL, or raise MediaError."""
    url = url.strip()
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        host = ""
    if not host or parts.scheme.lower() not in ("http", "https") or re.search(r"[\s\x00-\x1f]", url):
        raise MediaError("This is not a valid web address (http or https).")
    if host in DOWNLOAD_HOSTS:
        return DOWNLOAD_HOSTS[host]
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
    # Windows installs root certificates lazily and Python cannot trigger that,
    # so trust the Mozilla list in addition to the Windows store.
    context = ssl.create_default_context()
    context.load_verify_locations(certifi.where())
    try:
        with urllib.request.urlopen(request, timeout=20, context=context) as response:
            kind = response.headers.get_content_type()
    except urllib.error.HTTPError as e:
        e.close()
        raise MediaError(f"The server refused this link (HTTP {e.code}).") from None
    except (OSError, ValueError) as e:
        raise MediaError(f"The link could not be reached: {getattr(e, 'reason', e)}") from None
    is_file = Path(unquote(parts.path)).suffix.lower() in MEDIA_EXTENSIONS
    if (kind.startswith(("audio/", "video/")) and "mpegurl" not in kind) or (
            is_file and kind in ("application/octet-stream", "binary/octet-stream",
                                 "application/ogg")):
        return "generic"
    raise MediaError(
        "This site is not supported. Media Converter downloads from YouTube, Internet Archive, "
        "Wikimedia Commons and media.ccc.de, or from links that point directly to an audio or "
        "video file.")


class _Quiet:
    def debug(self, msg): pass
    info = warning = error = debug


def _ydl(extractor, **extra):
    os.environ["YTDLP_NO_PLUGINS"] = "1"
    from yt_dlp import YoutubeDL  # slow import, so only when a link is used
    return YoutubeDL({
        "allowed_extractors": [extractor], "logger": _Quiet(), "noprogress": True,
        "cachedir": False, "playlist_items": "1", "noplaylist": True, "socket_timeout": 20,
        "retries": 5, "ffmpeg_location": find_tool("ffmpeg"), **extra})


def _extract(ydl, url, download):
    from yt_dlp.utils import DownloadCancelled, YoutubeDLError
    try:
        data = ydl.extract_info(url.strip(), download=download)
    except DownloadCancelled:
        raise Cancelled from None
    except YoutubeDLError as e:
        text = re.sub(r"\x1b\[[0-9;]*m|^ERROR: ", "", str(e))
        text = re.split(r"; please report| \(caused by", text)[0]
        raise MediaError(f"The link could not be loaded: {text[:300]}") from None
    note = ""
    if data and "entries" in data:
        title, entries = data.get("title"), [e for e in data["entries"] if e]
        if (data.get("playlist_count") or 1) > 1:
            note = "This page contains several files; only the first one is used."
        data = entries[0] if entries else None
        if data:
            data["title"] = data.get("title") or title
    if not data:
        raise MediaError("No downloadable media was found at this link.")
    if data.get("is_live") or data.get("live_status") == "is_upcoming":
        raise MediaError("Live streams cannot be downloaded until they have ended.")
    return data, note


def link_info(url):
    """Media information without downloading. Many fields may be unknown."""
    with _ydl(check_url(url)) as ydl:
        data, note = _extract(ydl, url, download=False)
    audio_only = data.get("vcodec") == "none"
    known = data.get("vcodec") not in (None, "none")
    return MediaInfo(
        title=data.get("title") or "media", duration=data.get("duration") or 0,
        size=data.get("filesize") or data.get("filesize_approx") or 0,
        width=data.get("width") or 0, height=data.get("height") or 0,
        vcodec="" if audio_only else data["vcodec"] if known else "unknown",
        acodec=data.get("acodec") if data.get("acodec") not in (None, "none") else "unknown",
        sample_rate=data.get("asr") or 0, channels=data.get("audio_channels") or 0, note=note)


def download(url, opt, folder, task, on_progress=lambda fraction, projected: None):
    """Download into folder and return the probed file."""
    from yt_dlp.utils import DownloadCancelled, match_filter_func

    def hook(d):
        if task.cancelled:
            raise DownloadCancelled
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if d.get("status") == "downloading":
            on_progress(min(d.get("downloaded_bytes", 0) / total, 1.0) if total else None, total)

    wanted = RESOLUTIONS[opt.resolution]
    extra = {"format": "bv*+ba/b" if opt.is_video else "ba/b",
             "outtmpl": {"default": str(Path(folder) / "download.%(ext)s")},
             "merge_output_format": "mkv", "progress_hooks": [hook],
             "match_filter": match_filter_func("!is_live")}
    if opt.is_video:
        # Among equal resolutions prefer the wanted codec: faster, and "Best" can copy it.
        extra["format_sort"] = [f"res:{wanted}" if wanted else "res",
                                f"vcodec:{_CODEC_IDS[opt.codec]}"]
        if opt.format == "mp4":
            extra["format_sort"].append("acodec:aac")
    extractor = check_url(url)
    for attempt in range(1, 4):
        task.check()
        try:
            with _ydl(extractor, **extra) as ydl:
                data, _ = _extract(ydl, url, download=True)
            break
        except MediaError as e:
            # YouTube now and then hands out stream addresses that do not work. Asking
            # again gives new ones.
            if attempt == 3 or "HTTP Error 403" not in str(e):
                raise
            for file in Path(folder).glob("download.*"):
                file.unlink()
            time.sleep(attempt)
    task.check()
    files = sorted(Path(folder).glob("download.*"), key=lambda p: p.stat().st_size)
    if not files:
        raise MediaError("The download did not produce a file.")
    info = probe(files[-1])
    info.title = data.get("title") or "media"
    return info


def run_job(source, opt, out_dir, task, on_stage=lambda text: None,
            on_progress=lambda fraction, projected: None):
    """Full pipeline for a file path or URL. Returns (info, output path)."""
    if not is_url(source):
        on_stage("Reading file…")
        info = probe(source)
        on_stage("Converting…")
        return info, convert(info, opt, out_dir, task, on_progress)
    with tempfile.TemporaryDirectory(prefix=TEMP_PREFIX, ignore_cleanup_errors=True) as tmp:
        on_stage("Downloading…")
        info = download(source, opt, tmp, task, on_progress)
        on_stage("Converting…")
        return info, convert(info, opt, out_dir, task, on_progress)


def clean_stale_temp():
    """Remove download folders left behind by a crash more than a day ago."""
    for folder in Path(tempfile.gettempdir()).glob(TEMP_PREFIX + "*"):
        try:
            if time.time() - folder.stat().st_mtime > 86400:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass
