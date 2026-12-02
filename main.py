
import os
import uuid
import subprocess
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, UploadFile, File, Form, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

app = FastAPI(title="VIDEO ENHANCER API", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DATA = Path("/tmp/video-enhancer")
DATA.mkdir(parents=True, exist_ok=True)

MAX_SIZE = 250 * 1024 * 1024

ALLOWED = {".mp4", ".mov", ".mkv", ".webm"}

jobs = {}


@app.get("/")
def home():
    return {
        "name": "VIDEO ENHANCER",
        "status": "Online",
        "version": "1.0"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.get("/api/options")
def options():
    return {
        "resolutions": ["720p", "1080p"],
        "formats": ["mp4"],
        "features": [
            "video_upload",
            "video_sharpening",
            "noise_reduction",
            "audio_processing",
            "job_tracking",
            "video_download"
        ]
    }


def process_video(
    job_id,
    source,
    output,
    resolution,
    sharpen,
    denoise,
    keep_audio
):
    try:
        jobs[job_id]["status"] = "processing"

        height = 720 if resolution == "720p" else 1080
        width = 1280 if resolution == "720p" else 1920

        filters = [
            f"scale='if(gte(iw,ih),{width},-2)':"
            f"'if(gte(iw,ih),-2,{height})':flags=lanczos"
        ]

        if denoise:
            filters.append("hqdn3d=1.5:1.5:6:6")

        if sharpen:
            filters.append("unsharp=5:5:0.6:3:3:0")

        command = [
            "ffmpeg",
            "-y",
            "-i", str(source),
            "-vf", ",".join(filters),
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart"
        ]

        if keep_audio:
            command += ["-c:a", "aac", "-b:a", "192k"]
        else:
            command += ["-an"]

        command.append(str(output))

        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=900
        )

        if result.returncode != 0:
            raise RuntimeError("FFmpeg processing failed")

        jobs[job_id]["status"] = "completed"
        jobs[job_id]["download_url"] = (
            f"/api/download/{job_id}"
        )

    except Exception as error:
        jobs[job_id]["status"] = "failed"
        jobs[job_id]["error"] = str(error)

    finally:
        if source.exists():
            source.unlink()


@app.post("/api/enhance")
async def enhance(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    resolution: Literal["720p", "1080p"] = Form("720p"),
    sharpen: bool = Form(True),
    denoise: bool = Form(False),
    keep_audio: bool = Form(True)
):
    extension = Path(file.filename or "").suffix.lower()

    if extension not in ALLOWED:
        raise HTTPException(
            400, "Unsupported video format"
        )

    job_id = str(uuid.uuid4())

    source = DATA / f"{job_id}{extension}"
    output = DATA / f"{job_id}_enhanced.mp4"

    size = 0

    try:
        with source.open("wb") as destination:
            while True:
                chunk = await file.read(1024 * 1024)

                if not chunk:
                    break

                size += len(chunk)

                if size > MAX_SIZE:
                    raise HTTPException(
                        413, "Maximum video size is 250 MB"
                    )

                destination.write(chunk)
    except Exception:
        source.unlink(missing_ok=True)
        raise

    if size == 0:
        source.unlink(missing_ok=True)
        raise HTTPException(400, "Empty video")

    jobs[job_id] = {
        "status": "queued",
        "resolution": resolution,
        "download_url": None,
        "error": None
    }

    background_tasks.add_task(
        process_video,
        job_id,
        source,
        output,
        resolution,
        sharpen,
        denoise,
        keep_audio
    )

    return {
        "job_id": job_id,
        "status": "queued",
        "status_url": f"/api/jobs/{job_id}"
    }


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs.get(job_id)

    if not job:
        raise HTTPException(404, "Job not found")

    return {
        "job_id": job_id,
        **job
    }


@app.get("/api/download/{job_id}")
def download(job_id: str):
    job = jobs.get(job_id)

    if not job or job["status"] != "completed":
        raise HTTPException(
            404, "Video is not ready"
        )

    output = DATA / f"{job_id}_enhanced.mp4"

    if not output.exists():
        raise HTTPException(
            404, "Video file not found"
        )

    return FileResponse(
        output,
        media_type="video/mp4",
        filename="enhanced_video.mp4"
      )
      
