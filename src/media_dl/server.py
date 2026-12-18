"""The page: paste a link, pick what is wanted, watch it come, save the file.

It listens on this machine only. Other devices of the home network reach it
through the Home Toolbox, which forwards them here, so every request seems to
come from this machine and the checks below go by what the request says of
itself:

- the Host it names must be this machine or a name it was started with
  (`--trusted-host`): a web page elsewhere cannot point a name of its own here;
- a request that changes something must be JSON and, when a browser sent it,
  come from this page: another site's page cannot start a download;
- only links to videos of YouTube and Bilibili are taken (`links`), and only a
  finished file of the downloads folder is ever sent or shown;
- fetching as the person signed in to Chrome, and showing a file in the
  Finder, are for the page opened on this machine itself (its Host is
  localhost), unless started with `--chrome-from-lan`. A browser cannot name
  another Host than the one it opened, so this holds for every page on another
  device; a program on the home network that writes its own requests can name
  any Host, so it is a line for the household's browsers, not a wall.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel

from .jobs import KINDS, QUALITIES, Queue, Refused
from .links import pick

PAGE = Path(__file__).parent / "static" / "index.html"
HERE = {"localhost", "127.0.0.1", "::1"}
LINKS_MAX = 20  # links taken from one paste


class Ask(BaseModel):
    text: str
    kind: str = "mp4"
    quality: str = "1080"
    chrome: bool = False


class Named(BaseModel):
    name: str


def _name(host: str | None) -> str:
    """The machine a Host header names, without the port."""
    return (urlsplit("//" + (host or "")).hostname or "").lower()


def create_app(queue: Queue, trusted: tuple[str, ...] = (), chrome_away: bool = False) -> FastAPI:
    app = FastAPI(title="media-dl", docs_url=None, redoc_url=None, openapi_url=None)
    known = HERE | {t.lower() for t in trusted if t}

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = _name(request.headers.get("host"))
        if host not in known:
            return PlainTextResponse("this page is not served under that name", status_code=403)
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc.lower() != (request.headers.get("host") or "").lower():
                return PlainTextResponse("not from this page", status_code=403)
            if "application/json" not in request.headers.get("content-type", ""):
                return PlainTextResponse("not from this page", status_code=403)
        return await call_next(request)

    def here(request: Request) -> bool:
        """The page is open on this machine itself: only there is a Finder to show a file in."""
        return _name(request.headers.get("host")) in HERE

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(PAGE, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})

    @app.get("/api/state")
    def state(request: Request) -> dict:
        return {
            "jobs": queue.views(),
            "files": queue.files(),
            "folder": str(queue.out),
            "free": shutil.disk_usage(queue.out).free,
            "here": here(request),
            "chrome": here(request) or chrome_away,
            "kinds": list(KINDS),
            "qualities": list(QUALITIES),
        }

    @app.post("/api/jobs")
    def add(ask: Ask, request: Request):
        if ask.chrome and not (here(request) or chrome_away):
            return JSONResponse({"message": "「用 Chrome 的登录」只能在这台 Mac 自己的页面上用"}, status_code=403)
        links = pick(ask.text)[:LINKS_MAX]
        if not links:
            return JSONResponse({"message": "没看到链接：把视频页的地址贴进来"}, status_code=400)
        taken, refused = [], []
        for link in links:
            try:
                taken.append(queue.add(link, ask.kind, ask.quality, ask.chrome).view())
            except Refused as e:
                refused.append({"link": link, "message": str(e)})
        if not taken:
            return JSONResponse({"message": refused[0]["message"], "refused": refused}, status_code=400)
        return {"jobs": taken, "refused": refused}

    @app.post("/api/jobs/{job_id}/stop")
    def stop(job_id: str) -> dict:
        return {"stopped": queue.stop(job_id)}

    @app.api_route("/files/{name}", methods=["GET", "HEAD"])
    def file(name: str) -> FileResponse:
        path = queue.file(name)
        if path is None:
            raise HTTPException(404, "no such file")
        return FileResponse(path, filename=path.name)

    @app.post("/api/reveal")
    def reveal(named: Named, request: Request) -> dict:
        if not here(request) or sys.platform != "darwin":
            raise HTTPException(403, "only on the Mac itself")
        path = queue.file(named.name)
        if path is None:
            raise HTTPException(404, "no such file")
        subprocess.run(["open", "-R", str(path)], check=False)
        return {"shown": path.name}

    return app


def serve(out: Path, port: int, trusted: tuple[str, ...] = (), chrome_away: bool = False) -> None:
    import uvicorn

    uvicorn.run(create_app(Queue(out), trusted, chrome_away), host="127.0.0.1", port=port, log_level="warning")
