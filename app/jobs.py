from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from threading import Lock
from typing import Any


@dataclass
class JobState:
    id: str
    status: str = "queued"
    progress: int = 0
    message: str = "Waiting to start"
    source_name: str = ""
    mode_requested: str = "auto"
    mode_used: str = "pending"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    output_url: str | None = None
    preview_url: str | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, JobState] = {}
        self._lock = Lock()

    def create(self, job: JobState) -> None:
        with self._lock:
            self._jobs[job.id] = job

    def get(self, job_id: str) -> JobState | None:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **changes: Any) -> JobState | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            for key, value in changes.items():
                if hasattr(job, key):
                    setattr(job, key, value)
            return job

    def patch_metrics(self, job_id: str, **metrics: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job:
                job.metrics.update(metrics)
