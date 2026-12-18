"""media-dl: a YouTube or Bilibili link in, an MP4, MP3 or WAV out.

    uv run media-dl <link>                    # MP4, up to 1080p
    uv run media-dl <link> --as mp3           # the sound only
    uv run media-dl <link> <link> --as wav
    uv run media-dl <link> --quality best     # the sharpest the site has
    uv run media-dl <link> --chrome           # as the person signed in to Chrome on this Mac
    uv run media-dl serve                     # the page, on http://localhost:8795
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .jobs import KINDS, QUALITIES, Queue, Refused
from .links import pick

OUT = Path(__file__).resolve().parents[2] / "downloads"
PORT = 8795


def _size(n: float) -> str:
    return f"{n / 1024**3:.2f} GB" if n >= 1024**3 else f"{n / 1024**2:.1f} MB"


def get(args: argparse.Namespace) -> int:
    queue = Queue(args.out)
    links = [u for text in args.links for u in pick(text)] or args.links
    jobs = []
    for link in links:
        try:
            jobs.append(queue.add(link, args.kind, args.quality, args.chrome))
        except Refused as e:
            print(f"{link}\n  {e}", file=sys.stderr)
    shown = ""
    try:
        while any(j.state in ("waiting", "running") for j in jobs):
            now = next((j for j in jobs if j.state == "running"), None)
            line = f"{(now.title or now.url)[:50]}  {now.stage}" + (f" {now.percent:.0f}%" if now.percent is not None else "") if now else ""
            if line != shown and sys.stderr.isatty():
                print("\r\033[K" + line, end="", file=sys.stderr, flush=True)
                shown = line
            time.sleep(0.3)
    except KeyboardInterrupt:
        for j in jobs:
            queue.stop(j.id)
    if sys.stderr.isatty():
        print("\r\033[K", end="", file=sys.stderr)
    for j in jobs:
        if j.state == "done":
            print(f"{queue.out / j.file}  ({_size(j.size)}{', ' + j.note if j.note else ''})")
        else:
            print(f"{j.url}\n  {j.error or '停止了'}", file=sys.stderr)
    return 0 if jobs and all(j.state == "done" for j in jobs) else 1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["serve"]:
        p = argparse.ArgumentParser(prog="media-dl serve", description="The page: paste a link, get the file.")
        p.add_argument("--port", type=int, default=PORT)
        p.add_argument("--out", type=Path, default=OUT, help=f"where the files go (default {OUT})")
        p.add_argument("--trusted-host", action="append", default=[], help="another name this page is reached by, such as this Mac's address on the home network")
        p.add_argument("--chrome-from-lan", action="store_true", help="let pages on other devices fetch as the person signed in to Chrome on this Mac (by default only the page on this Mac may)")
        args = p.parse_args(argv[1:])
        from .server import serve

        print(f"http://localhost:{args.port}  (files in {args.out})")
        serve(args.out, args.port, tuple(args.trusted_host), args.chrome_from_lan)
        return 0
    p = argparse.ArgumentParser(prog="media-dl", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("links", nargs="+", help="links to videos of YouTube or Bilibili (a share message with a link in it will do)")
    p.add_argument("--as", dest="kind", choices=KINDS, default="mp4")
    p.add_argument("--quality", choices=list(QUALITIES), default="1080", help="the largest picture taken, for mp4 (default 1080)")
    p.add_argument("--chrome", action="store_true", help="fetch as the person signed in to Chrome on this Mac (Bilibili gives 1080p only so)")
    p.add_argument("--out", type=Path, default=OUT, help=f"where the files go (default {OUT})")
    return get(p.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
