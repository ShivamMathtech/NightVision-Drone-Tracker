from __future__ import annotations

import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

ProgressCallback = Callable[[int, str, dict], None]


@dataclass
class Detection:
    track_id: int
    box: tuple[int, int, int, int]
    confidence: float
    label: str = "drone candidate"

    @property
    def centroid(self) -> tuple[int, int]:
        x, y, w, h = self.box
        return x + w // 2, y + h // 2


class CentroidTracker:
    def __init__(self, max_distance: float = 100.0, max_missing: int = 18) -> None:
        self.max_distance = max_distance
        self.max_missing = max_missing
        self.next_id = 1
        self.objects: dict[int, tuple[int, int]] = {}
        self.missing: dict[int, int] = {}

    def update(self, boxes: list[tuple[int, int, int, int]], confidences: list[float]) -> list[Detection]:
        centroids = [(x + w // 2, y + h // 2) for x, y, w, h in boxes]
        detections: list[Detection] = []

        if not self.objects:
            for box, centroid, confidence in zip(boxes, centroids, confidences):
                track_id = self._register(centroid)
                detections.append(Detection(track_id, box, confidence))
            return detections

        if not centroids:
            for track_id in list(self.objects):
                self.missing[track_id] += 1
                if self.missing[track_id] > self.max_missing:
                    self._deregister(track_id)
            return []

        object_ids = list(self.objects.keys())
        object_points = np.array([self.objects[i] for i in object_ids], dtype=np.float32)
        input_points = np.array(centroids, dtype=np.float32)
        distances = np.linalg.norm(object_points[:, None, :] - input_points[None, :, :], axis=2)

        used_rows: set[int] = set()
        used_cols: set[int] = set()
        assignments: dict[int, int] = {}

        for row in np.argsort(distances.min(axis=1)):
            col = int(distances[row].argmin())
            if row in used_rows or col in used_cols or distances[row, col] > self.max_distance:
                continue
            track_id = object_ids[row]
            self.objects[track_id] = centroids[col]
            self.missing[track_id] = 0
            assignments[col] = track_id
            used_rows.add(row)
            used_cols.add(col)

        for row, track_id in enumerate(object_ids):
            if row not in used_rows:
                self.missing[track_id] += 1
                if self.missing[track_id] > self.max_missing:
                    self._deregister(track_id)

        for col, centroid in enumerate(centroids):
            if col not in used_cols:
                assignments[col] = self._register(centroid)

        for index, box in enumerate(boxes):
            detections.append(Detection(assignments[index], box, confidences[index]))
        return detections

    def _register(self, centroid: tuple[int, int]) -> int:
        track_id = self.next_id
        self.next_id += 1
        self.objects[track_id] = centroid
        self.missing[track_id] = 0
        return track_id

    def _deregister(self, track_id: int) -> None:
        self.objects.pop(track_id, None)
        self.missing.pop(track_id, None)


def night_vision(frame: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.8, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    enhanced = cv2.GaussianBlur(enhanced, (3, 3), 0)
    green = np.zeros_like(frame)
    green[:, :, 1] = enhanced
    green[:, :, 0] = (enhanced * 0.10).astype(np.uint8)
    green[:, :, 2] = (enhanced * 0.06).astype(np.uint8)
    scanlines = np.zeros_like(enhanced)
    scanlines[::4, :] = 8
    green[:, :, 1] = cv2.subtract(green[:, :, 1], scanlines)
    return green


def draw_hud(frame: np.ndarray, detections: list[Detection], selected: Detection | None, frame_index: int, fps: float) -> np.ndarray:
    height, width = frame.shape[:2]
    green = (70, 255, 90)
    dim = (45, 130, 60)
    red = (50, 70, 255)

    cv2.rectangle(frame, (8, 8), (width - 8, height - 8), dim, 1)
    cv2.putText(frame, "NIGHT VISION // DRONE TRACK", (24, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.72, green, 2)
    cv2.putText(frame, f"TIME {frame_index / max(fps, 1):06.2f}s", (width - 220, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.58, green, 1)
    cv2.line(frame, (width // 2 - 20, height // 2), (width // 2 + 20, height // 2), dim, 1)
    cv2.line(frame, (width // 2, height // 2 - 20), (width // 2, height // 2 + 20), dim, 1)

    for detection in detections:
        x, y, w, h = detection.box
        colour = green if selected and detection.track_id == selected.track_id else dim
        thickness = 2 if colour == green else 1
        cv2.rectangle(frame, (x, y), (x + w, y + h), colour, thickness)
        cv2.putText(frame, f"ID {detection.track_id} {detection.confidence:.2f}", (x, max(18, y - 7)), cv2.FONT_HERSHEY_SIMPLEX, 0.48, colour, 1)

    if selected:
        x, y, w, h = selected.box
        cx, cy = selected.centroid
        bracket = max(12, min(w, h) // 4)
        for sx, sy, ex, ey in [
            (x, y + bracket, x, y), (x, y, x + bracket, y),
            (x + w - bracket, y, x + w, y), (x + w, y, x + w, y + bracket),
            (x, y + h - bracket, x, y + h), (x, y + h, x + bracket, y + h),
            (x + w - bracket, y + h, x + w, y + h), (x + w, y + h - bracket, x + w, y + h),
        ]:
            cv2.line(frame, (sx, sy), (ex, ey), green, 3)
        cv2.circle(frame, (cx, cy), 5, red, 2)
        cv2.putText(frame, "TARGET LOCK", (x, max(25, y - 28)), cv2.FONT_HERSHEY_SIMPLEX, 0.62, green, 2)
    else:
        cv2.putText(frame, "SCANNING...", (width // 2 - 70, height - 28), cv2.FONT_HERSHEY_SIMPLEX, 0.62, green, 1)

    return frame


def detect_motion(frame: np.ndarray, subtractor: cv2.BackgroundSubtractor, min_area: int, tracker: CentroidTracker) -> list[Detection]:
    blurred = cv2.GaussianBlur(frame, (5, 5), 0)
    mask = subtractor.apply(blurred)
    _, mask = cv2.threshold(mask, 210, 255, cv2.THRESH_BINARY)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=1)
    mask = cv2.dilate(mask, kernel, iterations=2)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    frame_area = frame.shape[0] * frame.shape[1]
    boxes: list[tuple[int, int, int, int]] = []
    confidences: list[float] = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if area < min_area or area > frame_area * 0.20:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        aspect = w / max(h, 1)
        if aspect < 0.18 or aspect > 5.5:
            continue
        fill = area / max(w * h, 1)
        confidence = float(np.clip(0.30 + min(area / max(min_area * 10, 1), 0.45) + fill * 0.20, 0.30, 0.94))
        boxes.append((x, y, w, h))
        confidences.append(confidence)

    return tracker.update(boxes, confidences)


def select_target(detections: list[Detection], previous_id: int | None, frame_shape: tuple[int, int, int]) -> Detection | None:
    if not detections:
        return None
    for detection in detections:
        if previous_id is not None and detection.track_id == previous_id:
            return detection
    height, width = frame_shape[:2]
    centre = np.array([width / 2, height / 2])
    return max(
        detections,
        key=lambda d: (d.box[2] * d.box[3]) * 1.2 - np.linalg.norm(np.array(d.centroid) - centre) * 2,
    )


def _load_yolo(model_path: Path):
    try:
        from ultralytics import YOLO
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("Ultralytics is not installed. Install requirements-yolo.txt first.") from exc
    return YOLO(str(model_path))


def _detect_yolo(model, frame: np.ndarray, confidence: float, target_class: str) -> list[Detection]:
    results = model.track(frame, persist=True, conf=confidence, verbose=False, tracker="bytetrack.yaml")
    detections: list[Detection] = []
    if not results:
        return detections
    result = results[0]
    if result.boxes is None:
        return detections
    names = result.names
    boxes_xyxy = result.boxes.xyxy.cpu().numpy()
    scores = result.boxes.conf.cpu().numpy()
    classes = result.boxes.cls.cpu().numpy().astype(int)
    ids = result.boxes.id
    track_ids = ids.cpu().numpy().astype(int) if ids is not None else np.arange(1, len(boxes_xyxy) + 1)
    target = target_class.strip().lower()

    for xyxy, score, class_id, track_id in zip(boxes_xyxy, scores, classes, track_ids):
        label = str(names.get(int(class_id), class_id))
        if target and target not in label.lower():
            continue
        x1, y1, x2, y2 = map(int, xyxy)
        detections.append(Detection(int(track_id), (x1, y1, max(1, x2 - x1), max(1, y2 - y1)), float(score), label))
    return detections


def process_video(
    input_path: Path,
    output_path: Path,
    preview_path: Path,
    mode: str,
    model_path: Path | None,
    confidence: float,
    min_area: int,
    apply_nvg: bool,
    target_class: str,
    callback: ProgressCallback,
) -> dict:
    capture = cv2.VideoCapture(str(input_path))
    if not capture.isOpened():
        raise RuntimeError("The uploaded video could not be opened.")

    fps = float(capture.get(cv2.CAP_PROP_FPS) or 25.0)
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    width = width if width > 0 else 1280
    height = height if height > 0 else 720

    temp_path = output_path.with_suffix(".raw.mp4")
    writer = cv2.VideoWriter(str(temp_path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    if not writer.isOpened():
        capture.release()
        raise RuntimeError("Could not initialise video output encoder.")

    available_model = model_path is not None and model_path.exists()
    mode_used = "yolo" if mode == "yolo" or (mode == "auto" and available_model) else "motion"
    if mode_used == "yolo" and not available_model:
        capture.release()
        writer.release()
        raise RuntimeError("YOLO mode requires a custom .pt model in the models folder or uploaded through the UI.")

    yolo_model = _load_yolo(model_path) if mode_used == "yolo" else None
    subtractor = cv2.createBackgroundSubtractorMOG2(history=240, varThreshold=28, detectShadows=False)
    centroid_tracker = CentroidTracker(max_distance=max(width, height) * 0.10, max_missing=20)

    frame_index = 0
    selected_id: int | None = None
    total_detections = 0
    frames_with_target = 0
    trail: list[tuple[int, int]] = []
    previous_point: tuple[int, int] | None = None
    last_speed = 0.0
    peak_confidence = 0.0

    callback(1, f"Initialising {mode_used.upper()} tracker", {"mode_used": mode_used})
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        frame_index += 1

        if mode_used == "yolo":
            detections = _detect_yolo(yolo_model, frame, confidence, target_class)
        else:
            detections = detect_motion(frame, subtractor, min_area, centroid_tracker)

        selected = select_target(detections, selected_id, frame.shape)
        if selected:
            selected_id = selected.track_id
            point = selected.centroid
            trail.append(point)
            trail = trail[-80:]
            if previous_point:
                last_speed = math.dist(previous_point, point) * fps
            previous_point = point
            frames_with_target += 1
            peak_confidence = max(peak_confidence, selected.confidence)
        total_detections += len(detections)

        rendered = night_vision(frame) if apply_nvg else frame.copy()
        if len(trail) > 1:
            for index in range(1, len(trail)):
                cv2.line(rendered, trail[index - 1], trail[index], (40, 180, 70), 1)
        rendered = draw_hud(rendered, detections, selected, frame_index, fps)
        writer.write(rendered)

        if frame_index == 1 or frame_index % max(1, int(fps // 2)) == 0:
            cv2.imwrite(str(preview_path), rendered, [cv2.IMWRITE_JPEG_QUALITY, 84])
            progress = int((frame_index / total_frames) * 100) if total_frames else min(95, frame_index // 5)
            target_metrics = {
                "detections_current": len(detections),
                "detections_total": total_detections,
                "target_locked": bool(selected),
                "track_id": selected.track_id if selected else None,
                "confidence": round(selected.confidence, 3) if selected else 0,
                "speed_px_s": round(last_speed, 1),
                "position": list(selected.centroid) if selected else None,
                "processed_frames": frame_index,
                "total_frames": total_frames,
                "mode_used": mode_used,
            }
            callback(min(progress, 98), "Tracking drone candidates", target_metrics)

    capture.release()
    writer.release()

    if frame_index == 0:
        temp_path.unlink(missing_ok=True)
        raise RuntimeError("The video did not contain readable frames.")

    callback(98, "Finalising browser-compatible video", {"processed_frames": frame_index})
    _transcode_for_browser(temp_path, output_path)
    temp_path.unlink(missing_ok=True)

    lock_ratio = frames_with_target / max(frame_index, 1)
    return {
        "mode_used": mode_used,
        "processed_frames": frame_index,
        "duration_seconds": round(frame_index / max(fps, 1), 2),
        "fps": round(fps, 2),
        "resolution": f"{width}x{height}",
        "detections_total": total_detections,
        "frames_with_target": frames_with_target,
        "target_lock_ratio": round(lock_ratio, 3),
        "peak_confidence": round(peak_confidence, 3),
        "average_detections_per_frame": round(total_detections / max(frame_index, 1), 3),
    }


def _transcode_for_browser(source: Path, destination: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        shutil.move(str(source), str(destination))
        return
    command = [
        ffmpeg,
        "-y",
        "-i",
        str(source),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-an",
        str(destination),
    ]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        shutil.move(str(source), str(destination))
