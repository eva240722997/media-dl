import threading
import time

import pytest

from media_dl import jobs as J

YT = "https://www.youtube.com/watch?v=EeYQtAfxW8k"


def wait(job, *states, s=3.0):
    end = time.time() + s
    while job.state not in states and time.time() < end:
        time.sleep(0.01)
    assert job.state in states, job.state


def made(name="片子 [EeYQtAfxW8k] 1920x1080.mp4", info=None, gate=None):
    """A stand-in for yt-dlp: writes a file of that name."""

    def fetch(job, out, tell):
        tell(title="片子", stage="下载画面", percent=40.0)
        if gate:
            gate.wait(3)
        if job.stop.is_set():
            raise RuntimeError("stopped")
        (out / name).write_bytes(b"x" * 2048)
        return out / name, {"title": "片子", "width": 1920, "height": 1080} | (info or {})

    return fetch


def test_what_is_asked_of_the_downloader(tmp_path):
    video = J.options("mp4", "720", tmp_path, tmp_path / "t", chrome=False)
    assert video["format"] == "bv*[height<=1280][width<=1280]+ba/b[height<=1280][width<=1280]/bv*+ba/b"  # the frame of 720, either way up
    assert video["format_sort"] == ["res:720", "fps", "vcodec:h264", "acodec:aac"] and video["merge_output_format"] == "mp4"
    assert video["noplaylist"] and "cookiesfrombrowser" not in video  # one video, as an anonymous visitor
    best = J.options("mp4", "best", tmp_path, tmp_path / "t", False)
    assert best["format"] == "bv*+ba/b" and best["format_sort"][0] == "res"
    sound = J.options("wav", "1080", tmp_path, tmp_path / "t", chrome=True)
    assert sound["format"] == "ba/b" and sound["postprocessors"][0] == {"key": "FFmpegExtractAudio", "preferredcodec": "wav", "preferredquality": "0"}
    assert sound["cookiesfrombrowser"] == ("chrome",)  # only when asked
    assert sound["paths"] == {"home": str(tmp_path), "temp": str(tmp_path / "t")}


def test_a_job_runs_and_its_file_is_listed(tmp_path):
    (tmp_path / J.PARTS / "old").mkdir(parents=True)  # left by a run that was cut off
    q = J.Queue(tmp_path, fetch=made())
    assert not (tmp_path / J.PARTS).exists()
    job = q.add("https://youtu.be/EeYQtAfxW8k?si=x", "mp4", "1080")
    wait(job, "done")
    assert (job.url, job.site, job.title, job.file, job.size, job.note, job.percent) == (YT, "youtube", "片子", "片子 [EeYQtAfxW8k] 1920x1080.mp4", 2048, "1920×1080", 100.0)
    (tmp_path / "notes.txt").write_text("not media")
    assert [f["name"] for f in q.files()] == ["片子 [EeYQtAfxW8k] 1920x1080.mp4"]
    assert q.file("片子 [EeYQtAfxW8k] 1920x1080.mp4") == tmp_path / "片子 [EeYQtAfxW8k] 1920x1080.mp4"
    assert q.file("notes.txt") is None and q.file("../x.mp4") is None  # only a finished file of the folder, by its exact name


def test_what_is_refused_and_a_button_pressed_twice(tmp_path, monkeypatch):
    gate = threading.Event()
    q = J.Queue(tmp_path, fetch=made(gate=gate))
    for link, kind, quality in (("https://vimeo.com/1", "mp4", "1080"), (YT, "flac", "1080"), (YT, "mp4", "4320")):
        with pytest.raises(J.Refused):
            q.add(link, kind, quality)
    first = q.add(YT, "mp3")
    assert q.add("https://youtu.be/EeYQtAfxW8k", "mp3") is first and len(q.views()) == 1  # the same link and kind while it runs: the same job
    assert q.add(YT, "wav") is not first
    gate.set()
    monkeypatch.setattr(J.shutil, "disk_usage", lambda p: type("U", (), {"free": J.FREE_MIN - 1})())
    with pytest.raises(J.Refused, match="硬盘"):
        q.add(YT, "mp4")


def test_a_job_can_be_stopped_and_a_failure_is_said_plainly(tmp_path):
    gate = threading.Event()
    q = J.Queue(tmp_path, fetch=made(gate=gate), at_once=1)
    running, waiting = q.add(YT, "mp4"), q.add("https://www.bilibili.com/video/BV1S7BiYDEuC", "mp3")
    wait(running, "running")
    assert (running.stage, running.percent) == ("下载画面", 40.0)
    assert q.stop(waiting.id) and waiting.state == "stopped"
    assert q.stop(running.id)
    gate.set()
    wait(running, "stopped")
    assert not q.stop(running.id) and not q.stop("nobody") and q.files() == []

    def blocked(job, out, tell):
        raise RuntimeError("ERROR: [youtube] x: Sign in to confirm you're not a bot")

    failed = J.Queue(tmp_path, fetch=blocked).add(YT, "mp4")
    wait(failed, "failed")
    assert failed.error == "网站要求登录才给这个视频。勾上「用 Chrome 的登录」再试一次。"
    assert "更新" in J.explain("something new", False) and "直播" in J.explain("does not pass filter (!is_live)", False)


def test_a_bilibili_video_taken_small_without_a_sign_in_says_why(tmp_path):
    small = {"width": 854, "height": 480}
    job = J.Queue(tmp_path, fetch=made("片 [BV1] 854x480.mp4", small)).add("https://www.bilibili.com/video/BV1S7BiYDEuC", "mp4", "1080")
    wait(job, "done")
    assert job.note.startswith("854×480，比要的低")
    asked = J.Queue(tmp_path, fetch=made("片 [BV1] 854x480.mp4", small)).add("https://www.bilibili.com/video/BV1S7BiYDEuC", "mp4", "480")
    wait(asked, "done")
    assert asked.note == "854×480"  # what was asked for
    wide = J.Queue(tmp_path, fetch=made("片 [BV1] 1920x866.mp4", {"width": 1920, "height": 866})).add("https://www.bilibili.com/video/BV1S7BiYDEuC", "mp4", "1080")
    wait(wide, "done")
    assert wide.note == "1920×866"  # a wide video's 1080
    sharp = J.Queue(tmp_path, fetch=made("片 [x] 3840x2160.mp4", {"width": 3840, "height": 2160, "vcodec": "vp09.00.50.08"})).add(YT, "mp4", "best")
    wait(sharp, "done")
    assert sharp.note.startswith("3840×2160 · VP9")  # a file the Mac's own player may not open
