# NightVision Drone Tracker

A local FastAPI + OpenCV application that reproduces the supplied tactical night-vision dashboard and lets you upload a video for drone/candidate tracking.

## Features

- Tactical night-vision control dashboard
- Drag-and-drop video upload
- Asynchronous processing with live progress and preview frames
- Built-in motion/centroid tracking with no AI model required
- Optional Ultralytics YOLO + ByteTrack support using a custom drone `.pt` model
- Target bounding boxes, IDs, confidence, motion trail and HUD overlay
- Browser-compatible processed MP4 output and download
- Video validation and a 1.5 GB configured upload limit

## Fastest Windows setup

1. Install **Python 3.11 or 3.12** and tick **Add Python to PATH**.
2. Extract this folder.
3. Double-click `run_windows.bat`.
4. Open `http://127.0.0.1:8000` if it does not open automatically.
5. Upload a video, select `AUTO` or `MOTION`, then click **START TRACKING**.

## Custom YOLO setup

A generic COCO model normally does not contain a `drone` class. For accurate detection, use a custom model trained on drones.

1. Double-click `run_windows_yolo.bat`, or install manually:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-yolo.txt
python -m uvicorn app.main:app --reload
```

2. Open the dashboard.
3. Click **UPLOAD CUSTOM .PT MODEL** and select `best.pt`.
4. Select **CUSTOM YOLO**.
5. Keep target class as `drone`, or set it to the exact class name used during training.

Ultralytics track mode creates the tracker during inference; this project uses `persist=True` and ByteTrack to retain IDs across video frames.

## Linux/macOS setup

```bash
chmod +x run_linux.sh
./run_linux.sh
```

For YOLO, install `requirements-yolo.txt` instead of `requirements.txt`.

## FFmpeg

The backend uses FFmpeg when available to convert output to H.264 for reliable browser playback. Without FFmpeg, it retains OpenCV's MP4 output. On Windows, install FFmpeg and add it to PATH for best compatibility.

## Tracking modes

### AUTO
Uses the newest `.pt` model in `models/` when available. Otherwise falls back to motion tracking.

### MOTION
Uses MOG2 background subtraction, contour filtering, centroid association and target persistence. It works best when the camera is static or only moves slightly. Adjust **Minimum Area** to reject tiny noise or include small distant drones.

### CUSTOM YOLO
Uses your custom Ultralytics model and ByteTrack. This is the recommended mode for moving cameras, cluttered backgrounds and reliable drone classification.

## API

- `GET /api/health` – service and model status
- `POST /api/models` – upload a custom `.pt` model
- `POST /api/jobs` – upload a video and start tracking
- `GET /api/jobs/{id}` – poll processing status and metrics
- `GET /api/jobs/{id}/download` – download processed MP4

## Important limitations

- Motion detection identifies moving candidates; it cannot prove an object is a drone.
- Drone classification accuracy depends on the quality and classes of the custom YOLO model.
- Pixel speed is an image-plane estimate, not real-world velocity.
- GPS, physical range and altitude require actual telemetry/camera calibration and are not inferred from a normal video.
- Use the system lawfully and respect privacy, aviation and site-security rules.

## Project structure

```text
app/
  main.py          FastAPI endpoints and job orchestration
  jobs.py          Thread-safe in-memory job state
  tracker.py       OpenCV night vision, motion detection, YOLO and HUD
static/
  index.html       Tactical dashboard
  styles.css       Responsive UI styling
  app.js           Upload, polling, playback and canvas visualisation
models/            Optional custom .pt weights
outputs/           Processed videos and preview frames
uploads/           Temporary uploads
sample/            Demo video
```
