from fastapi import FastAPI, UploadFile, File, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pathlib import Path
from app.core.config import settings
from app.utils.ffmpeg_helpers import check_ffmpeg
from app.processors.subtitle_processor import check_whisper
from app.models.schemas import HealthResponse
from app.routers import subtitles, highlights, scenes, thumbnails, voice, clips
import os
import secrets
import asyncio
from app.utils.file_utils import validate_video_upload, save_upload

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description=(
        "Video Editor API - Auto subtitles, highlights, scene detection, "
        "thumbnails, voice enhancement, and short-form clips"
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Authenticate before parsing multipart uploads. A missing or short secret never opens access.
processing_lock = asyncio.Lock()


@app.middleware("http")
async def authenticate_and_bound(request: Request, call_next):
    if request.method == "GET" and request.url.path == "/health":
        return await call_next(request)
    if request.method == "OPTIONS":
        return await call_next(request)
    token = os.getenv("VIDEO_EDITOR_TOKEN", "")
    if len(token) < 32:
        return JSONResponse(status_code=503, content={"detail": "Service not configured"})
    authorization = request.headers.get("authorization", "")
    if not secrets.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if not length.isascii() or not length.isdecimal():
            return JSONResponse(status_code=411, content={"detail": "Content-Length required"})
        if int(length) > (settings.MAX_UPLOAD_SIZE_MB + 1) * 1024 * 1024:
            return JSONResponse(status_code=413, content={"detail": "Payload too large"})
        if processing_lock.locked():
            return JSONResponse(status_code=429, content={"detail": "Processing busy"})
        async with processing_lock:
            response = await call_next(request)
    else:
        response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


app.include_router(subtitles.router, prefix=settings.API_PREFIX)
app.include_router(highlights.router, prefix=settings.API_PREFIX)
app.include_router(scenes.router, prefix=settings.API_PREFIX)
app.include_router(thumbnails.router, prefix=settings.API_PREFIX)
app.include_router(voice.router, prefix=settings.API_PREFIX)
app.include_router(clips.router, prefix=settings.API_PREFIX)


@app.get("/", tags=["root"])
async def root():
    return {
        "name": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "docs": "/docs",
        "endpoints": {
            "subtitles": f"{settings.API_PREFIX}/subtitles/generate",
            "highlights": f"{settings.API_PREFIX}/highlights/detect",
            "scenes": f"{settings.API_PREFIX}/scenes/detect-transitions",
            "thumbnails": f"{settings.API_PREFIX}/thumbnails/generate",
            "voice": f"{settings.API_PREFIX}/voice/enhance",
            "clips": f"{settings.API_PREFIX}/clips/create",
        },
    }


@app.get("/health", response_model=HealthResponse, tags=["health"])
async def health_check():
    return HealthResponse(
        status="healthy",
        version=settings.VERSION,
        ffmpeg_available=check_ffmpeg(),
        whisper_available=check_whisper(),
    )


@app.post(f"{settings.API_PREFIX}/upload", tags=["upload"])
async def upload_video(file: UploadFile = File(...)):
    ext = await validate_video_upload(file)
    content = await file.read()
    filename = save_upload(content, ext)
    file_path = Path(filename)
    filename = file_path.name

    return {
        "filename": filename,
        "original_name": file.filename,
        "size_bytes": len(content),
        "path": str(file_path),
    }


@app.get(f"{settings.API_PREFIX}/download/{{filename:path}}", tags=["download"])
async def download_file(filename: str):
    base = settings.OUTPUT_DIR.resolve()
    file_path = (base / filename).resolve()
    if (
        not filename
        or Path(filename).is_absolute()
        or any(part in (".", "..") for part in filename.split("/"))
        or not file_path.is_relative_to(base)
    ):
        raise HTTPException(status_code=404, detail="File not found")
    if file_path.is_file():
        return FileResponse(
            path=str(file_path),
            filename=file_path.name,
            media_type="application/octet-stream",
        )
    return JSONResponse(status_code=404, content={"detail": "File not found"})
