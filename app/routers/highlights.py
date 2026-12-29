from fastapi import APIRouter, UploadFile, File, HTTPException, Query
from app.utils.file_utils import validate_video_upload, save_upload
from app.models.schemas import HighlightResponse, Highlight
from app.processors.highlight_processor import detect_highlights
from app.core.config import settings
from pathlib import Path

router = APIRouter(prefix="/highlights", tags=["highlights"])


@router.post("/detect", response_model=HighlightResponse)
async def detect_video_highlights(
    file: UploadFile = File(...),
    threshold: float = Query(default=settings.HIGHLIGHT_THRESHOLD, ge=0, le=1),
):
    ext = await validate_video_upload(file)
    content = await file.read()

    saved_path = save_upload(content, ext)
    filename = Path(saved_path).name

    try:
        settings.HIGHLIGHT_THRESHOLD = threshold
        result = detect_highlights(saved_path)
        return HighlightResponse(
            filename=filename,
            highlights=[Highlight(**h) for h in result["highlights"]],
            total_duration=result["total_duration"],
        )
    except Exception:
        raise HTTPException(status_code=500, detail="Processing failed") from None
