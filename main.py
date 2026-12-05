"""AutoEditor – FastAPI backend.

Serves the frontend, manages uploads, and orchestrates video processing
jobs via WebSocket-reported background tasks.
"""

import asyncio
import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from processing import process_video, get_media_info

# ---------------------------------------------------------------------------
# Paths (relative to this file's directory)
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "output"
TEMP_DIR = BASE_DIR / "temp"
FRONTEND_DIR = BASE_DIR / "frontend"

VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".flv"}
AUDIO_EXTS = {".mp3", ".wav", ".aac", ".flac", ".ogg", ".m4a"}

# ---------------------------------------------------------------------------
# App & state
# ---------------------------------------------------------------------------
app = FastAPI(title="AutoEditor API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory stores
jobs: dict[str, dict[str, Any]] = {}
uploaded_files: dict[str, dict[str, Any]] = {}
ws_connections: dict[str, list[WebSocket]] = {}

# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------

@app.on_event("startup")
async def startup():
    for d in (UPLOAD_DIR, OUTPUT_DIR, TEMP_DIR):
        d.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Static files & index
# ---------------------------------------------------------------------------

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
async def index():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return JSONResponse({"error": "Frontend not found"}, status_code=404)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _file_type(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    return "unknown"


async def broadcast(job_id: str, message: dict):
    """Send a JSON message to all WebSocket clients subscribed to *job_id*."""
    payload = json.dumps(message)
    for ws in list(ws_connections.get(job_id, [])):
        try:
            await ws.send_text(payload)
        except Exception:
            ws_connections[job_id].remove(ws)


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------

@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...)):
    results: list[dict] = []
    for f in files:
        file_id = uuid.uuid4().hex
        safe_name = f.filename or "file"
        dest = UPLOAD_DIR / f"{file_id}_{safe_name}"
        content = await f.read()
        dest.write_bytes(content)

        info = {
            "id": file_id,
            "name": safe_name,
            "path": str(dest),
            "size": len(content),
            "type": _file_type(safe_name),
        }
        uploaded_files[file_id] = info
        results.append(info)

    return {"files": results}


# ---------------------------------------------------------------------------
# Process
# ---------------------------------------------------------------------------

@app.post("/api/process")
async def process(body: dict):
    file_ids: list[str] = body.get("file_ids", [])
    options: dict = body.get("options", {})

    job_id = uuid.uuid4().hex
    names = [uploaded_files[fid]["name"] for fid in file_ids if fid in uploaded_files]
    job_name = ", ".join(names) if names else f"Job {job_id[:8]}"

    jobs[job_id] = {
        "id": job_id,
        "name": job_name,
        "status": "queued",
        "progress": 0,
        "stage": "",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "file_ids": file_ids,
        "options": options,
        "results": [],
        "output_files": [],
        "error": None,
    }

    asyncio.create_task(run_processing(job_id))
    return {"job_id": job_id}


# ---------------------------------------------------------------------------
# Jobs CRUD
# ---------------------------------------------------------------------------

@app.get("/api/jobs")
async def list_jobs():
    sorted_jobs = sorted(jobs.values(), key=lambda j: j["created_at"], reverse=True)
    return {"jobs": sorted_jobs}


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    if job_id not in jobs:
        return JSONResponse({"error": "Job not found"}, status_code=404)
    return jobs[job_id]


@app.delete("/api/jobs/{job_id}")
async def delete_job(job_id: str):
    job = jobs.pop(job_id, None)
    if job is None:
        return JSONResponse({"error": "Job not found"}, status_code=404)
    # Remove output files
    for r in job.get("results", []):
        try:
            p = r.get("path", "")
            if p and os.path.isfile(p):
                os.remove(p)
        except OSError:
            pass
    return {"ok": True}


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------

@app.get("/api/download/{job_id}/{filename:path}")
async def download(job_id: str, filename: str):
    if job_id not in jobs:
        return JSONResponse({"error": "Job not found"}, status_code=404)
    job = jobs[job_id]
    target_name = os.path.basename(filename)
    for r in job.get("results", []):
        if os.path.basename(r.get("path", "")) == target_name or r.get("name") == target_name:
            if os.path.isfile(r["path"]):
                return FileResponse(r["path"], filename=target_name)
    direct_file = OUTPUT_DIR / job_id / filename
    if direct_file.is_file():
        return FileResponse(str(direct_file), filename=target_name)
    return JSONResponse({"error": "File not found"}, status_code=404)


# ---------------------------------------------------------------------------
# Delete uploaded file
# ---------------------------------------------------------------------------

@app.delete("/api/files/{file_id}")
async def delete_file(file_id: str):
    info = uploaded_files.pop(file_id, None)
    if info is None:
        return JSONResponse({"error": "File not found"}, status_code=404)
    try:
        if os.path.isfile(info["path"]):
            os.remove(info["path"])
    except OSError:
        pass
    return {"ok": True}


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------

@app.websocket("/ws/{job_id}")
async def ws_endpoint(ws: WebSocket, job_id: str):
    await ws.accept()
    ws_connections.setdefault(job_id, []).append(ws)
    try:
        # Keep alive until client disconnects
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        conns = ws_connections.get(job_id, [])
        if ws in conns:
            conns.remove(ws)


# ---------------------------------------------------------------------------
# Background processing
# ---------------------------------------------------------------------------

async def run_processing(job_id: str):
    job = jobs.get(job_id)
    if not job:
        return

    job["status"] = "processing"
    job["progress"] = 0

    try:
        valid_file_ids = [fid for fid in job.get("file_ids", []) if fid in uploaded_files]
        if not valid_file_ids:
            raise ValueError("No se encontraron archivos válidos para procesar.")

        options = dict(job.get("options", {}))

        # If a background music file_id is set, resolve its path
        music_id = options.get("background_music_id")
        if music_id and music_id in uploaded_files:
            options["background_music_path"] = uploaded_files[music_id]["path"]

        # Create per-job output & temp dirs
        job_output = str(OUTPUT_DIR / job_id)
        job_temp = str(TEMP_DIR / job_id)
        os.makedirs(job_output, exist_ok=True)
        os.makedirs(job_temp, exist_ok=True)

        loop = asyncio.get_event_loop()
        total_files = len(valid_file_ids)
        all_results = []

        for file_idx, fid in enumerate(valid_file_ids):
            input_info = uploaded_files[fid]
            input_path = input_info["path"]
            if not os.path.isfile(input_path):
                continue

            prefix = f"[{file_idx + 1}/{total_files}] " if total_files > 1 else ""

            def make_progress_cb(f_idx: int, pfx: str):
                def cb(pct: int, stage: str, detail: str):
                    span = 100 / total_files
                    overall = int(f_idx * span + (pct * span / 100))
                    job["progress"] = min(overall, 99)
                    job["stage"] = f"{pfx}{stage}"
                    asyncio.run_coroutine_threadsafe(
                        broadcast(job_id, {
                            "type": "progress",
                            "progress": job["progress"],
                            "stage": job["stage"],
                            "detail": detail,
                        }),
                        loop,
                    )
                return cb

            output_files = await loop.run_in_executor(
                None,
                process_video,
                input_path,
                job_output,
                job_temp,
                options,
                make_progress_cb(file_idx, prefix),
            )

            for fp in output_files:
                if os.path.isfile(fp):
                    all_results.append({
                        "name": os.path.basename(fp),
                        "path": fp,
                        "size": os.path.getsize(fp),
                    })

        job["results"] = all_results
        job["output_files"] = all_results
        job["progress"] = 100
        job["stage"] = "Completado"
        job["status"] = "completed"

        await broadcast(job_id, {"type": "complete", "results": all_results, "output_files": all_results})

    except Exception as exc:
        job["status"] = "failed"
        job["error"] = str(exc)
        job["stage"] = "Error"
        await broadcast(job_id, {"type": "error", "message": str(exc)})

    finally:
        # Clean up temp dir
        job_temp_dir = TEMP_DIR / job_id
        if job_temp_dir.exists():
            shutil.rmtree(str(job_temp_dir), ignore_errors=True)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
