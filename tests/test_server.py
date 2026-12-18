import time

from fastapi.testclient import TestClient

from media_dl import jobs as J
from media_dl import server

JSON = {"Content-Type": "application/json"}


def app(tmp_path, trusted=()):
    def fetch(job, out, tell):
        (out / "片子 [EeYQtAfxW8k].mp3").write_bytes(b"x" * 10)
        return out / "片子 [EeYQtAfxW8k].mp3", {"title": "片子"}

    q = J.Queue(tmp_path, fetch=fetch)
    return TestClient(server.create_app(q, trusted), base_url="http://localhost:8795"), q


def test_a_pasted_link_becomes_a_job_and_its_file_can_be_saved(tmp_path):
    client, q = app(tmp_path)
    assert "视频下载" in client.get("/").text
    r = client.post("/api/jobs", json={"text": "看这个 https://youtu.be/EeYQtAfxW8k 还有 https://vimeo.com/1", "kind": "mp3"})
    assert r.status_code == 200 and [j["url"] for j in r.json()["jobs"]] == ["https://www.youtube.com/watch?v=EeYQtAfxW8k"]
    assert r.json()["refused"] == [{"link": "https://vimeo.com/1", "message": "只收 YouTube 和 B 站的链接"}]
    for _ in range(200):
        if q.jobs[0].state == "done":
            break
        time.sleep(0.01)
    state = client.get("/api/state").json()
    assert state["jobs"][0]["state"] == "done" and [f["name"] for f in state["files"]] == ["片子 [EeYQtAfxW8k].mp3"] and state["here"] is True
    got = client.get("/files/片子 [EeYQtAfxW8k].mp3")
    assert got.status_code == 200 and got.content == b"x" * 10 and "attachment" in got.headers["content-disposition"]
    assert client.head("/files/片子 [EeYQtAfxW8k].mp3").headers["content-length"] == "10"
    assert client.get("/files/nothing.mp3").status_code == 404 and client.get("/files/..%2Fpyproject.toml").status_code == 404


def test_what_the_page_refuses(tmp_path):
    client, _ = app(tmp_path)
    assert client.post("/api/jobs", json={"text": "没有链接"}).status_code == 400
    assert client.post("/api/jobs", json={"text": "https://vimeo.com/1"}).json()["message"] == "只收 YouTube 和 B 站的链接"
    ask = {"text": "https://youtu.be/EeYQtAfxW8k"}
    assert client.post("/api/jobs", json=ask, headers={"Origin": "https://evil.example"}).status_code == 403  # another site's page
    assert client.post("/api/jobs", content="text=https://youtu.be/EeYQtAfxW8k", headers={"Content-Type": "application/x-www-form-urlencoded"}).status_code == 403  # a form any page can send
    assert client.get("/api/state", headers={"Host": "rebind.example:8795"}).status_code == 403  # a name of someone else's pointed here
    assert client.post("/api/jobs", json=ask, headers={"Origin": "http://localhost:8795"}).status_code == 200


def test_the_home_network_reaches_it_by_the_names_it_was_started_with_and_only_the_mac_shows_a_file(tmp_path, monkeypatch):
    client, _ = app(tmp_path, trusted=("home.local", "192.168.1.20"))
    away = {"Host": "home.local:18795"}
    assert client.get("/api/state", headers=away).json()["here"] is False
    assert client.get("/api/state", headers={"Host": "192.168.1.20:18795"}).status_code == 200
    (tmp_path / "a.mp4").write_bytes(b"x")
    ran = []
    monkeypatch.setattr(server.subprocess, "run", lambda cmd, check: ran.append(cmd))
    monkeypatch.setattr(server.sys, "platform", "darwin")
    assert client.post("/api/reveal", json={"name": "a.mp4"}, headers=away).status_code == 403 and ran == []
    assert client.post("/api/reveal", json={"name": "a.mp4"}).json() == {"shown": "a.mp4"} and ran == [["open", "-R", str(tmp_path / "a.mp4")]]
    assert client.post("/api/reveal", json={"name": "../a.mp4"}).status_code == 404


def test_chrome_sign_in_is_for_the_page_on_the_mac_unless_started_otherwise(tmp_path):
    client, q = app(tmp_path, trusted=("home.local",))
    away, ask = {"Host": "home.local:18795"}, {"text": "https://youtu.be/EeYQtAfxW8k", "kind": "mp3", "chrome": True}
    assert client.get("/api/state", headers=away).json()["chrome"] is False and client.get("/api/state").json()["chrome"] is True
    assert client.post("/api/jobs", json=ask, headers=away).status_code == 403 and q.jobs == []
    assert client.post("/api/jobs", json=ask).json()["jobs"][0]["chrome"] is True
    assert client.post("/api/jobs", json=ask | {"chrome": False, "kind": "wav"}, headers=away).status_code == 200
    opened = TestClient(server.create_app(J.Queue(tmp_path, fetch=lambda job, out, tell: (_ for _ in ()).throw(RuntimeError("x"))), ("home.local",), chrome_away=True), base_url="http://localhost:8795")
    assert opened.get("/api/state", headers=away).json()["chrome"] is True and opened.post("/api/jobs", json=ask, headers=away).status_code == 200
