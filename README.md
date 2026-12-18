# media-dl

Paste a YouTube or Bilibili link, get an MP4, MP3 or WAV on this Mac. A local page and a command; nothing is uploaded anywhere.

```sh
uv run media-dl serve                       # the page: http://localhost:8795
uv run media-dl <link>                      # MP4, up to 1080p
uv run media-dl <link> --as mp3             # sound only (best VBR)
uv run media-dl <link> <link> --as wav      # sound only, uncompressed
uv run media-dl <link> --quality best       # the sharpest the site has, 4K too (720 and 480 also)
uv run media-dl <link> --chrome             # as the person signed in to Chrome on this Mac
```

Files land in `downloads/` (`--out` to change), named `title [id].ext`; an MP4 has its size in the name (`… 1920x1080.mp4`).
Needs `ffmpeg` and `deno` (`brew install ffmpeg deno`); yt-dlp does the fetching.

## What it takes

- One video per link: `youtube.com/watch`, `youtu.be`, Shorts, `bilibili.com/video/BV…` (with `?p=N`), `b23.tv` share links, bangumi episodes.
  A share message with a link inside it, or several links a line each, is fine. Playlists, channels and streams that are live are refused, and so is every other site.
- MP4 takes the largest picture that fits the quality's frame (1920×1080 for `1080`, either way up) and prefers H.264 + AAC, which every player opens.
  A wide video's `1080` is therefore 1920×866. `best` takes whatever is largest; above 1080p YouTube has only VP9 and AV1, and a VP9 MP4 hung this Mac's
  own preview when tried (2026-12-17) — IINA or VLC play it.
- **Chrome sign-in is off unless asked for** (the checkbox, or `--chrome`). A site sometimes asks for it, or keeps its sharper pictures for people signed in.
  The first use makes macOS ask for the Keychain. On the page it can be ticked only when the page is open on the Mac itself;
  `serve --chrome-from-lan` lets other devices tick it.

## The page on the home network

It listens on 127.0.0.1 only. Home Toolbox (`~/workspace/home-swiss-tools/tools.json`, card `media-dl`) forwards port 18795 to it and starts it with
`--trusted-host` for each name the Mac is reached by; a Host that is not one of those is refused, and so is a POST from another site's page.
"保存到这台设备" sends the file to the phone or laptop that has the page open.

## If a site stops working

Sites change and the downloader follows: `uv lock --upgrade-package yt-dlp && uv sync`.

## Checks

```sh
uv run pytest -q && uv run ruff check src tests
```
