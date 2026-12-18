"""Downloads: one job a link, a few at a time, each told of as it goes.

A job is a link and what is wanted of it: `mp4` (picture and sound), `mp3` or
`wav` (sound only). yt-dlp fetches, ffmpeg joins or converts. Nothing is sent
to the site but an anonymous visit, unless the job asks for Chrome's sign-in.
"""

from __future__ import annotations

import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .links import LinkError, tidy

KINDS = ("mp4", "mp3", "wav")
# The frame a quality fits in: its short side and its long side. A cap on the short side alone
# takes a wide video a step too large (2392x1080 for "1080"), a size YouTube has only in VP9 and
# AV1, and a VP9 MP4 hung this Mac's own preview (measured 2026-12-17). Within the frame the
# H.264 picture is there: 1920x866 for that video.
QUALITIES = {"best": None, "1080": (1080, 1920), "720": (720, 1280), "480": (480, 854)}
NAME = "%(title).120B [%(id)s]"  # the video's id keeps two videos of one title apart
MEDIA = (".mp4", ".mp3", ".wav")
PARTS = ".part"  # unfinished downloads, a folder a job, inside the downloads folder
AT_ONCE = 2
WAITING = 20  # jobs that may wait their turn: a page gone wrong cannot queue a thousand
KEPT = 30  # finished jobs remembered for the page
FREE_MIN = 2 * 1024**3  # bytes of free disk below which nothing new is started
STAGE = {"Merger": "合并画面和声音", "ExtractAudio": "转换音频"}


class Refused(ValueError):
    """A job that is not taken. The message is for the page."""


class _Silent:
    """yt-dlp prints its errors itself unless given a logger; they reach the page through the job."""

    def debug(self, message: str) -> None: ...
    def warning(self, message: str) -> None: ...
    def error(self, message: str) -> None: ...


def options(kind: str, quality: str, out: Path, tmp: Path, chrome: bool) -> dict:
    """What yt-dlp is asked for."""
    from yt_dlp.utils import match_filter_func

    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _Silent(),
        "noplaylist": True,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 4,
        "paths": {"home": str(out), "temp": str(tmp)},
        "match_filter": match_filter_func("!is_live"),  # a stream that has not ended would never finish
    }
    if kind == "mp4":
        frame = QUALITIES[quality]
        fits = f"[height<={frame[1]}][width<={frame[1]}]" if frame else ""  # either way up: a phone's video is as tall as a film is wide
        opts |= {
            "format": f"bv*{fits}+ba/b{fits}/bv*+ba/b" if fits else "bv*+ba/b",  # nothing of that frame: the nearest there is
            # the largest picture of the frame, the smoothest of those, then H.264 and AAC, which every player reads
            "format_sort": [f"res:{frame[0]}" if frame else "res", "fps", "vcodec:h264", "acodec:aac"],
            "merge_output_format": "mp4",
            "outtmpl": NAME + " %(resolution)s.%(ext)s",  # the size is in the name: the same video taken sharper is another file
            "postprocessors": [{"key": "FFmpegMetadata"}],
        }
    else:
        opts |= {
            "format": "ba/b",
            "outtmpl": NAME + ".%(ext)s",
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": kind, "preferredquality": "0"}, {"key": "FFmpegMetadata"}],
        }
    if chrome:
        opts["cookiesfrombrowser"] = ("chrome",)
    return opts


def explain(error: Exception | str, chrome: bool) -> str:
    """A failure in the words of someone who only pasted a link."""
    text = str(error).replace("ERROR: ", "").strip()
    low = text.lower()
    if "keychain" in low or "decrypt" in low or "cookies database" in low or ("cookie" in low and "permission" in low):
        return "读不到 Chrome 的登录信息：在这台 Mac 的屏幕上允许访问钥匙串，或者去掉「用 Chrome 的登录」再试。"
    if "sign in" in low or "not a bot" in low or "login" in low or "members-only" in low or "private video" in low or "cookies" in low:
        return "网站要求登录才给这个视频。" + ("这台 Mac 的 Chrome 里登录这个网站后再试。" if chrome else "勾上「用 Chrome 的登录」再试一次。")
    if "does not pass filter" in low or "is_live" in low:
        return "这个视频正在直播：结束之后再下载。"
    if "unavailable" in low or "removed" in low or "not available in your country" in low or "geo" in low or "deleted" in low:
        return "这个视频看不了（删除了、不公开，或者这个地区不给看）。"
    if "ffmpeg" in low and ("not found" in low or "not installed" in low):
        return "找不到 ffmpeg：brew install ffmpeg"
    return text[:300] + "。如果这个链接在浏览器里能看，多半是下载器该更新了：uv lock --upgrade-package yt-dlp && uv sync"


@dataclass
class Job:
    url: str
    site: str
    kind: str
    quality: str = "1080"
    chrome: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    state: str = "waiting"  # waiting, running, done, failed, stopped
    title: str = ""
    stage: str = ""
    percent: float | None = None
    speed: float | None = None  # bytes a second
    eta: float | None = None  # seconds
    file: str = ""  # the finished file's name
    size: int = 0
    note: str = ""
    error: str = ""
    added: float = field(default_factory=time.time)
    stop: threading.Event = field(default_factory=threading.Event, repr=False)

    def view(self) -> dict:
        return {k: getattr(self, k) for k in ("id", "url", "site", "kind", "quality", "chrome", "state", "title", "stage", "percent", "speed", "eta", "file", "size", "note", "error", "added")}


def fetch(job: Job, out: Path, tell) -> tuple[Path, dict]:
    """Downloads one job with yt-dlp. `tell(**changes)` is called as it goes. Returns the finished file and what the site said of the video."""
    import yt_dlp
    from yt_dlp.utils import DownloadCancelled

    tmp = out / PARTS / job.id

    def progress(d: dict) -> None:
        if job.stop.is_set():
            raise DownloadCancelled("stopped")
        if d.get("status") != "downloading":
            return
        info = d.get("info_dict") or {}
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        picture = info.get("vcodec") not in (None, "none")
        tell(
            title=info.get("title") or job.title,
            stage="下载画面" if job.kind == "mp4" and picture and info.get("acodec") in (None, "none") else "下载声音" if job.kind == "mp4" and not picture else "下载",
            percent=round(100 * d.get("downloaded_bytes", 0) / total, 1) if total else None,
            speed=d.get("speed"),
            eta=d.get("eta"),
        )

    def after(d: dict) -> None:
        if job.stop.is_set():
            raise DownloadCancelled("stopped")
        if d.get("status") == "started" and d.get("postprocessor") in STAGE:
            tell(stage=STAGE[d["postprocessor"]], percent=None, speed=None, eta=None)

    opts = options(job.kind, job.quality, out, tmp, job.chrome) | {"progress_hooks": [progress], "postprocessor_hooks": [after]}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(job.url, download=True) or {}
        made = [Path(d["filepath"]) for d in info.get("requested_downloads") or [] if d.get("filepath")]
        if not made or not made[0].exists():
            raise RuntimeError("does not pass filter" if info.get("is_live") else "the download left no file")
        return made[0], info
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            tmp.parent.rmdir()  # gone with the last unfinished download
        except OSError:
            pass


class Queue:
    """The jobs of one downloads folder."""

    def __init__(self, out: Path, fetch=fetch, at_once: int = AT_ONCE, follow=None):
        self.out = Path(out).expanduser()
        self.out.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(self.out / PARTS, ignore_errors=True)  # what an earlier run left half done
        self.fetch, self.follow = fetch, follow
        self.jobs: list[Job] = []
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=at_once, thread_name_prefix="download")

    def add(self, url: str, kind: str = "mp4", quality: str = "1080", chrome: bool = False) -> Job:
        """Takes a link. Refused: a link that is not a video of the two sites, a kind that is not made, a full disk, a full queue."""
        if kind not in KINDS:
            raise Refused("只出 MP4、MP3 和 WAV")
        if quality not in QUALITIES:
            raise Refused("清晰度只有 最高、1080、720、480")
        try:
            site, address = tidy(url) if self.follow is None else tidy(url, self.follow)
        except LinkError as e:
            raise Refused(str(e)) from e
        if shutil.disk_usage(self.out).free < FREE_MIN:
            raise Refused("这台 Mac 的硬盘快满了：腾出空间再下载")
        quality = quality if kind == "mp4" else ""  # sound has no height
        with self.lock:
            busy = [j for j in self.jobs if j.state in ("waiting", "running")]
            if len(busy) >= WAITING:
                raise Refused("排队的太多了：等前面的下完")
            same = next((j for j in busy if (j.url, j.kind, j.quality) == (address, kind, quality)), None)
            if same:
                return same  # the button pressed twice
            job = Job(address, site, kind, quality, bool(chrome))
            self.jobs.append(job)
            done = [j for j in self.jobs if j.state not in ("waiting", "running")]
            for old in done[: max(0, len(done) - KEPT)]:
                self.jobs.remove(old)
        self.pool.submit(self.run, job)
        return job

    def run(self, job: Job) -> None:
        if job.stop.is_set():
            job.state = "stopped"
            return
        job.state, job.stage = "running", "读取视频信息"

        def tell(**changes) -> None:
            for k, v in changes.items():
                setattr(job, k, v)

        try:
            path, info = self.fetch(job, self.out, tell)
        except Exception as e:  # noqa: BLE001  whatever went wrong is the job's to report, never the queue's to die of
            if job.stop.is_set():
                job.state, job.stage = "stopped", ""
            else:
                job.state, job.stage, job.error = "failed", "", explain(e, job.chrome)
            return
        job.title = info.get("title") or job.title or path.stem
        job.file, job.size = path.name, path.stat().st_size
        width, height = info.get("width"), info.get("height")
        if job.kind == "mp4" and width and height:
            job.note = f"{width}×{height}"
            frame = QUALITIES.get(job.quality)
            if job.site == "bilibili" and not job.chrome and frame and max(width, height) < 0.7 * frame[1]:
                job.note += "，比要的低：视频本身可能只有这么清晰，也可能是 B 站不登录不给更高的（勾上「用 Chrome 的登录」再试）"
            if str(info.get("vcodec") or "").startswith(("vp9", "vp09")):
                job.note += " · VP9 编码：QuickTime 可能放不了，用 IINA 或 VLC"
        job.state, job.stage, job.percent, job.speed, job.eta = "done", "", 100.0, None, None

    def stop(self, job_id: str) -> bool:
        with self.lock:
            job = next((j for j in self.jobs if j.id == job_id), None)
        if job is None or job.state not in ("waiting", "running"):
            return False
        job.stop.set()
        if job.state == "waiting":
            job.state = "stopped"
        return True

    def views(self) -> list[dict]:
        with self.lock:
            return [j.view() for j in reversed(self.jobs)]

    def files(self) -> list[dict]:
        """The finished files in the folder, newest first."""
        found = [p for p in self.out.iterdir() if p.is_file() and p.suffix.lower() in MEDIA and not p.name.startswith(".")]
        return [{"name": p.name, "size": p.stat().st_size, "at": p.stat().st_mtime} for p in sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)]

    def file(self, name: str) -> Path | None:
        """A finished file by its name, and nothing else: the name comes from a page."""
        return next((self.out / f["name"] for f in self.files() if f["name"] == name), None)
