"""Which links are taken, and the address the downloader knows each by.

Only YouTube and Bilibili. The page is open to every device on the home network,
and a downloader that takes any address would fetch whatever it is pointed at.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit

YOUTUBE = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
BILIBILI = {"bilibili.com", "www.bilibili.com", "m.bilibili.com"}
SHORT = {"b23.tv"}  # Bilibili's share links: an address that only redirects
FOLLOW_S = 10.0

_URL = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+", re.ASCII)  # stops at the Chinese text a share message wraps its link in
_BARE = re.compile(r"^(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}/\S+$", re.ASCII)
_VIDEO = re.compile(r"/video/((?:BV|bv)[0-9A-Za-z]+|(?:av|AV)\d+)", re.ASCII)
_YT_ID = re.compile(r"[A-Za-z0-9_-]{6,20}", re.ASCII)


class LinkError(ValueError):
    """A link that is not taken. The message is for the person who pasted it."""


def pick(text: str) -> list[str]:
    """The links in what was pasted: a share message has a title around its link, and several links may come a line each."""
    found = [u.rstrip(".,;)") for u in _URL.findall(text)]
    if not found:
        found = ["https://" + line.strip() for line in text.splitlines() if _BARE.match(line.strip())]
    seen: list[str] = []
    for u in found:
        if u not in seen:
            seen.append(u)
    return seen


def _follow(url: str) -> str:
    """Where a share link leads: the address of its redirect, without opening the page it leads to."""

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.build_opener(Stay).open(request, timeout=FOLLOW_S) as r:
            return r.headers.get("Location") or ""
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            return e.headers.get("Location") or ""
        raise LinkError(f"短链接打不开（{e.code}）：换成视频页的完整地址") from e
    except OSError as e:
        raise LinkError("短链接打不开：换成视频页的完整地址") from e


def tidy(url: str, follow=_follow) -> tuple[str, str]:
    """The site and the address of a link that is taken; LinkError says why another is not."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not host:
        raise LinkError("这不是一个链接")
    if host in SHORT:
        if follow is None:
            raise LinkError("短链接又转到了另一个短链接")
        return tidy(follow(url), follow=None)  # one hop: what it leads to is checked like any other link
    if host in YOUTUBE:
        if host == "youtu.be":
            video = parts.path.strip("/").split("/")[0]
        elif parts.path == "/watch":
            video = (parse_qs(parts.query).get("v") or [""])[0]
        elif m := re.match(r"^/(?:shorts|live|embed)/([^/?#]+)", parts.path):
            video = m.group(1)
        else:
            raise LinkError("这是播放列表或频道页：贴其中一个视频的链接")
        if not _YT_ID.fullmatch(video):
            raise LinkError("看不出这是哪个视频：贴视频页的地址")
        return "youtube", f"https://www.youtube.com/watch?v={video}"
    if host in BILIBILI:
        if m := _VIDEO.search(parts.path):
            part = (parse_qs(parts.query).get("p") or [""])[0]
            return "bilibili", f"https://www.bilibili.com/video/{m.group(1)}/" + (f"?p={int(part)}" if part.isdigit() else "")
        if m := re.match(r"^/bangumi/play/((?:ep|ss)\d+)", parts.path):
            return "bilibili", f"https://www.bilibili.com/bangumi/play/{m.group(1)}"
        raise LinkError("贴视频页的地址（地址里有 BV 号）")
    raise LinkError("只收 YouTube 和 B 站的链接")
