import uuid
import math
from pathlib import Path
from fastapi import UploadFile, HTTPException
from app.core.config import settings
from app.utils.ffmpeg_helpers import get_video_info


async def validate_video_upload(file: UploadFile) -> str:
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename provided")

    ext = Path(file.filename).suffix.lower()
    if ext not in settings.ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format '{ext}'. Allowed: {settings.ALLOWED_VIDEO_EXTENSIONS}",
        )

    content = await file.read(settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024 + 1)
    size_mb = len(content) / (1024 * 1024)
    if not content:
        raise HTTPException(status_code=400, detail="Empty file")
    if size_mb > settings.MAX_UPLOAD_SIZE_MB:
        raise HTTPException(
            status_code=413,
            detail=f"File too large ({size_mb:.1f}MB). Max: {settings.MAX_UPLOAD_SIZE_MB}MB",
        )

    await file.seek(0)
    return ext


def save_upload(content: bytes, filename: str) -> str:
    # Ignore the caller's file stem and generate an unpredictable, contained name.
    ext = Path(filename).suffix if filename not in settings.ALLOWED_VIDEO_EXTENSIONS else filename
    if ext not in settings.ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Unsupported format")
    file_path = settings.UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"
    with file_path.open("xb") as destination:
        destination.write(content)
    try:
        info = get_video_info(str(file_path))
        duration = float(info["format"]["duration"])
        if not math.isfinite(duration) or not 0 < duration <= settings.MAX_VIDEO_DURATION_SECONDS:
            raise ValueError("Invalid duration")
        streams = [
            stream for stream in info.get("streams", []) if stream.get("codec_type") == "video"
        ]
        if not streams or any(
            int(st.get("width", 0)) > 1920 or int(st.get("height", 0)) > 1920 for st in streams
        ):
            raise ValueError("Unsupported video dimensions")
    except Exception:
        file_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=400, detail="Invalid media or exceeds processing limits"
        ) from None
    return str(file_path)


def output_path(filename: str, suffix: str, subdir: str = "") -> str:
    stem = Path(filename).stem
    out_dir = settings.OUTPUT_DIR / subdir if subdir else settings.OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    return str(out_dir / f"{stem}{suffix}")


def unique_filename(original: str, suffix: str) -> str:
    stem = Path(original).stem
    ext = Path(original).suffix
    return f"{stem}_{suffix}{ext}"
