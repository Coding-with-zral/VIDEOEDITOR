"""Local-only synthetic runtime check against the real Uvicorn HTTP entrypoint."""

import secrets
import shutil
import socket
import subprocess
import threading
import time

import httpx
import pytest
import uvicorn

from app.core.config import settings
from app.main import app


def test_owner_media_workflow_over_http(monkeypatch, tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and ffprobe required")
    uploads, outputs = tmp_path / "uploads", tmp_path / "outputs"
    uploads.mkdir()
    outputs.mkdir()
    monkeypatch.setattr(settings, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(settings, "OUTPUT_DIR", outputs)
    monkeypatch.setattr(settings, "HIGHLIGHT_THRESHOLD", settings.HIGHLIGHT_THRESHOLD)
    monkeypatch.delenv("VIDEO_EDITOR_TOKEN", raising=False)

    # An ephemeral synthetic pattern with a test tone, not customer media.
    fixture = tmp_path / "fixture.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=128x128:r=10",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:sample_rate=44100",
            "-t",
            "2",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            "-y",
            str(fixture),
        ],
        check=True,
        timeout=20,
    )
    media = fixture.read_bytes()

    # Bind only loopback, choose a free port atomically, and avoid remote services.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        server = uvicorn.Server(
            uvicorn.Config(app, loop="asyncio", http="h11", ws="none", log_level="warning")
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert server.started, "Synthetic HTTP server failed to start"
            with httpx.Client(
                base_url=f"http://127.0.0.1:{listener.getsockname()[1]}",
                trust_env=False,
                timeout=30,
            ) as client:
                assert client.get("/health").json()["ffmpeg_available"]
                assert client.get("/docs").status_code == 503
                assert client.post("/api/v1/upload", content=b"invalid").status_code == 503
                token = secrets.token_urlsafe(32)
                monkeypatch.setenv("VIDEO_EDITOR_TOKEN", token)
                auth = {"Authorization": f"Bearer {token}"}
                assert client.get("/docs").status_code == 401
                assert (
                    client.get("/docs", headers={"Authorization": "Bearer incorrect"}).status_code
                    == 401
                )
                assert client.post("/api/v1/upload", content=b"invalid").status_code == 401
                assert not list(uploads.iterdir())

                uploaded = client.post(
                    "/api/v1/upload", headers=auth, files={"file": ("../../fixture.mp4", media)}
                )
                assert uploaded.status_code == 200, uploaded.text
                assert uploaded.headers["cache-control"] == "no-store"
                assert uploaded.headers["x-content-type-options"] == "nosniff"
                assert uploaded.json()["filename"] != "fixture.mp4"
                assert uploaded.json()["size_bytes"] == len(media)

                def post_media(path, **kwargs):
                    result = client.post(
                        path, headers=auth, files={"file": ("fixture.mp4", media)}, **kwargs
                    )
                    assert result.status_code == 200, result.text
                    return result.json()

                def check_download(relative):
                    assert client.get(f"/api/v1/download/{relative}").status_code == 401
                    result = client.get(f"/api/v1/download/{relative}", headers=auth)
                    assert result.status_code == 200
                    assert result.headers["cache-control"] == "no-store"
                    assert result.content == (outputs / relative).read_bytes()
                    assert result.content
                    return result.content

                thumbnails = post_media("/api/v1/thumbnails/generate?count=1")
                assert thumbnails["total_count"] == 1
                assert check_download(thumbnails["thumbnails"][0]).startswith(b"\xff\xd8")

                clips = post_media(
                    "/api/v1/clips/create",
                    data={"content_type": "manual", "duration": "1", "max_clips": "1"},
                )
                assert clips["total_clips"] == 1
                assert b"ftyp" in check_download(clips["clips"][0]["output_file"])[:32]

                scenes = post_media("/api/v1/scenes/detect-transitions")
                assert scenes["total_scenes"] >= 1
                for transition in scenes["transitions"]:
                    check_download(transition["frame_before"])
                    check_download(transition["frame_after"])

                highlights = post_media("/api/v1/highlights/detect?threshold=1.0")
                assert highlights["total_duration"] > 0
                assert not highlights["highlights"]
                # A custom threshold must not poison subsequent automatic clipping.
                automatic = post_media(
                    "/api/v1/clips/create", data={"content_type": "auto", "max_clips": "1"}
                )
                assert automatic["total_clips"] == 1
                assert 0 < automatic["clips"][0]["score"] <= 1
                assert automatic["clips"][0]["end"] <= highlights["total_duration"] + 0.01
                assert b"ftyp" in check_download(automatic["clips"][0]["output_file"])[:32]

                voice = post_media("/api/v1/voice/enhance")
                assert b"ftyp" in check_download(voice["output_file"])[:32]

                # A malformed upload cannot leave a partially accepted artifact.
                before = set(uploads.iterdir())
                invalid = client.post(
                    "/api/v1/upload", headers=auth, files={"file": ("not-video.mp4", b"not-media")}
                )
                assert invalid.status_code == 400
                assert set(uploads.iterdir()) == before
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive(), "Synthetic HTTP server failed to stop"
