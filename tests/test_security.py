from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app
from app.core.config import settings
from app.utils import file_utils

TOKEN = "synthetic-test-token-only-0000000000"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def test_fail_closed(monkeypatch):
    monkeypatch.delenv("VIDEO_EDITOR_TOKEN", raising=False)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/docs").status_code == 503
        assert client.post("/api/v1/upload").status_code == 503


def test_protected_paths_and_uploads(monkeypatch, tmp_path):
    monkeypatch.setenv("VIDEO_EDITOR_TOKEN", TOKEN)
    monkeypatch.setattr(settings, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(settings, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(
        file_utils,
        "get_video_info",
        lambda _: {
            "format": {"duration": "1"},
            "streams": [{"codec_type": "video", "width": 100, "height": 100}],
        },
    )
    with TestClient(app) as client:
        assert client.get("/api/v1/download/something.mp4").status_code == 401
        assert client.post("/api/v1/clips/create").status_code == 401
        assert client.get("/docs", headers=AUTH).status_code == 200
        assert (
            client.post(
                "/api/v1/upload", files={"file": ("example.txt", b"hello")}, headers=AUTH
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/v1/upload", files={"file": ("example.mp4", b"")}, headers=AUTH
            ).status_code
            == 400
        )
        response = client.post(
            "/api/v1/upload", files={"file": ("../../example.mp4", b"synthetic")}, headers=AUTH
        )
        assert response.status_code == 200, response.text
        saved = Path(response.json()["path"])
        assert saved.parent == tmp_path
        assert saved.name.endswith(".mp4") and "example" not in saved.name
        assert saved.read_bytes() == b"synthetic"
        assert client.get(f"/api/v1/download/{saved.name}", headers=AUTH).content == b"synthetic"
        assert client.get("/api/v1/download/missing", headers=AUTH).status_code == 404
        assert (
            client.post(
                "/api/v1/upload", headers={**AUTH, "Content-Length": str(52 * 1024 * 1024)}
            ).status_code
            == 413
        )
        outside = tmp_path.parent / "outside-secret.txt"
        outside.write_text("test-only")
        (tmp_path / "link.mp4").symlink_to(outside)
        assert client.get("/api/v1/download/link.mp4", headers=AUTH).status_code == 404


def test_invalid_media_removed(monkeypatch, tmp_path):
    monkeypatch.setenv("VIDEO_EDITOR_TOKEN", TOKEN)
    monkeypatch.setattr(settings, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(
        file_utils, "get_video_info", lambda _: {"format": {"duration": "100000"}, "streams": []}
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/upload", files={"file": ("media.mp4", b"invalid")}, headers=AUTH
        )
        assert response.status_code == 400
        assert not list(tmp_path.iterdir())


def test_real_synthetic_video(monkeypatch, tmp_path):
    import shutil
    import subprocess
    import pytest

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and ffprobe are required for the synthetic media check")
    monkeypatch.setenv("VIDEO_EDITOR_TOKEN", TOKEN)
    uploads = tmp_path / "uploads"
    outputs = tmp_path / "outputs"
    uploads.mkdir()
    outputs.mkdir()
    monkeypatch.setattr(settings, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(settings, "OUTPUT_DIR", outputs)
    media = tmp_path / "fixture.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=128x128:r=10",
            "-t",
            "1",
            "-c:v",
            "mpeg4",
            "-y",
            str(media),
        ],
        check=True,
        timeout=15,
    )
    with TestClient(app) as client:
        result = client.post(
            "/api/v1/upload", files={"file": ("fixture.mp4", media.read_bytes())}, headers=AUTH
        )
        assert result.status_code == 200, result.text
        result = client.post(
            "/api/v1/thumbnails/generate?count=1",
            files={"file": ("fixture.mp4", media.read_bytes())},
            headers=AUTH,
        )
        assert result.status_code == 200, result.text
        assert result.json()["total_count"] == 1
        relative = result.json()["thumbnails"][0]
        assert (outputs / relative).is_file()
        fetched = client.get(f"/api/v1/download/{relative}", headers=AUTH)
        assert fetched.status_code == 200
        assert fetched.content.startswith(bytes.fromhex("ffd8"))
        assert client.get(f"/api/v1/download/{relative}").status_code == 401
