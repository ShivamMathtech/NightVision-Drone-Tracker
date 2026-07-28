from __future__ import annotations

import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .jobs import JobState, JobStore
from .tracker import process_video

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "outputs"
MODEL_DIR = BASE_DIR / "models"
for directory in (UPLOAD_DIR, OUTPUT_DIR, MODEL_DIR):
    directory.mkdir(parents=True, exist_ok=True)

ALLOWED_VIDEO_SUFFIXES = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}
MAX_UPLOAD_BYTES = 1_500 * 1024 * 1024

app = FastAPI(title="NightVision Drone Tracker", version="1.0.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/outputs", StaticFiles(directory=OUTPUT_DIR), name="outputs")

jobs = JobStore()
executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="drone-tracker")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict:
    model = _latest_model()
    return {
        "status": "operational",
        "custom_model_available": bool(model),
        "model_name": model.name if model else None,
    }


@app.post("/api/models")
async def upload_model(model: UploadFile = File(...)) -> dict:
    suffix = Path(model.filename or "").suffix.lower()
    if suffix != ".pt":
        raise HTTPException(status_code=400, detail="Only Ultralytics .pt model files are accepted.")
    safe_name = f"drone_model_{uuid.uuid4().hex[:8]}.pt"
    destination = MODEL_DIR / safe_name
    await _save_upload(model, destination, MAX_UPLOAD_BYTES)
    return {"message": "Model uploaded", "model_name": safe_name}


@app.post("/api/jobs", status_code=202)
async def create_job(
    video: UploadFile = File(...),
    mode: str = Form("auto"),
    confidence: float = Form(0.35),
    min_area: int = Form(90),
    apply_night_vision: bool = Form(True),
    target_class: str = Form("drone"),
) -> dict:
    suffix = Path(video.filename or "").suffix.lower()
    if suffix not in ALLOWED_VIDEO_SUFFIXES:
        raise HTTPException(status_code=400, detail=f"Unsupported video type: {suffix or 'unknown'}")
    if mode not in {"auto", "motion", "yolo"}:
        raise HTTPException(status_code=400, detail="Mode must be auto, motion or yolo.")
    if not 0.05 <= confidence <= 0.95:
        raise HTTPException(status_code=400, detail="Confidence must be between 0.05 and 0.95.")
    if not 10 <= min_area <= 100000:
        raise HTTPException(status_code=400, detail="Minimum area must be between 10 and 100000.")

    job_id = uuid.uuid4().hex
    input_path = UPLOAD_DIR / f"{job_id}{suffix}"
    output_path = OUTPUT_DIR / f"{job_id}_tracked.mp4"
    preview_path = OUTPUT_DIR / f"{job_id}_preview.jpg"
    await _save_upload(video, input_path, MAX_UPLOAD_BYTES)

    model_path = _latest_model()
    job = JobState(
        id=job_id,
        source_name=video.filename or input_path.name,
        mode_requested=mode,
        preview_url=f"/outputs/{preview_path.name}",
    )
    jobs.create(job)
    executor.submit(
        _run_job,
        job_id,
        input_path,
        output_path,
        preview_path,
        mode,
        model_path,
        confidence,
        min_area,
        apply_night_vision,
        target_class,
    )
    return job.to_dict()


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Tracking job not found.")
    return job.to_dict()


@app.get("/api/jobs/{job_id}/download")
def download_result(job_id: str) -> FileResponse:
    job = jobs.get(job_id)
    if not job or job.status != "completed":
        raise HTTPException(status_code=404, detail="Completed output not found.")
    output_path = OUTPUT_DIR / f"{job_id}_tracked.mp4"
    if not output_path.exists():
        raise HTTPException(status_code=404, detail="Output file is missing.")
    return FileResponse(output_path, filename=f"tracked_{job.source_name.rsplit('.', 1)[0]}.mp4", media_type="video/mp4")


def _run_job(
    job_id: str,
    input_path: Path,
    output_path: Path,
    preview_path: Path,
    mode: str,
    model_path: Path | None,
    confidence: float,
    min_area: int,
    apply_night_vision: bool,
    target_class: str,
) -> None:
    jobs.update(job_id, status="processing", progress=1, message="Opening video")

    def callback(progress: int, message: str, metrics: dict) -> None:
        jobs.update(job_id, progress=progress, message=message, mode_used=metrics.get("mode_used", jobs.get(job_id).mode_used if jobs.get(job_id) else "pending"))
        jobs.patch_metrics(job_id, **metrics)

    try:
        summary = process_video(
            input_path=input_path,
            output_path=output_path,
            preview_path=preview_path,
            mode=mode,
            model_path=model_path,
            confidence=confidence,
            min_area=min_area,
            apply_nvg=apply_night_vision,
            target_class=target_class,
            callback=callback,
        )
        jobs.update(
            job_id,
            status="completed",
            progress=100,
            message="Tracking complete",
            mode_used=summary["mode_used"],
            output_url=f"/outputs/{output_path.name}",
        )
        jobs.patch_metrics(job_id, **summary)
    except Exception as exc:
        jobs.update(job_id, status="failed", message="Tracking failed", error=str(exc))
    finally:
        input_path.unlink(missing_ok=True)


async def _save_upload(upload: UploadFile, destination: Path, max_bytes: int) -> None:
    size = 0
    try:
        with destination.open("wb") as target:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(status_code=413, detail="Uploaded file is too large.")
                target.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()


def _latest_model() -> Path | None:
    models = sorted(MODEL_DIR.glob("*.pt"), key=lambda path: path.stat().st_mtime, reverse=True)
    return models[0] if models else None
