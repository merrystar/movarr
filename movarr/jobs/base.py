"""Abstract job interface (ABC), structured progress/logging, and async JobManager."""

from __future__ import annotations

import asyncio
import inspect
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging
import time
from typing import Any, Awaitable, Callable

from cronsim import CronSim, CronSimError

log = logging.getLogger("movarr")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def validate_cron_expr(expr: str) -> tuple[bool, str]:
    """Validate a standard 5-field cron expression using cronsim."""
    cleaned = str(expr or "").strip()
    if not cleaned:
        return False, "Cron expression cannot be empty"
    try:
        base = datetime.now().astimezone().replace(second=0, microsecond=0)
        sim = CronSim(cleaned, base)
        next(sim)
        return True, ""
    except (CronSimError, StopIteration, ValueError) as exc:
        return False, str(exc) or "Invalid cron expression"


def next_cron_run(expr: str, base: datetime | None = None) -> datetime | None:
    """Compute the next execution datetime strictly after `base` (in local timezone)."""
    cleaned = str(expr or "").strip()
    if not cleaned:
        return None
    ref = base if base is not None else datetime.now().astimezone()
    if ref.tzinfo is None:
        ref = ref.astimezone()
    try:
        # CronSim already yields datetimes strictly greater than start_time
        sim = CronSim(cleaned, ref)
        return next(sim)
    except (CronSimError, StopIteration, ValueError):
        return None


@dataclass
class JobLogEntry:
    ts: str
    level: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"ts": self.ts, "level": self.level, "message": self.message}


@dataclass
class JobProgress:
    current: int = 0
    total: int = 0
    stage: str = ""
    detail: str = ""

    @property
    def percent(self) -> int:
        if self.total <= 0:
            return 0
        return max(0, min(100, int((self.current / self.total) * 100)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "current": self.current,
            "total": self.total,
            "percent": self.percent,
            "stage": self.stage,
            "detail": self.detail,
        }


def make_result_group(
    label_key: str,
    items: list[Any],
    *,
    kind: str = "changes",
    tone: str = "default",
) -> dict[str, Any]:
    """Build a structured result group for WebUI rendering (changes | issues | tags)."""
    return {
        "label_key": label_key,
        "kind": kind,
        "tone": tone,
        "items": items,
    }


def build_result_groups(*groups: dict[str, Any]) -> list[dict[str, Any]]:
    """Filter out empty result groups while preserving order."""
    return [g for g in groups if g.get("items")]


class JobRunContext:
    """Structured progress and log sink passed into BaseJob.run()."""

    def __init__(self, job_id: str, max_logs: int = 1000, echo_to_logger: bool = True) -> None:
        self.job_id = job_id
        self.progress = JobProgress()
        self.logs: deque[JobLogEntry] = deque(maxlen=max_logs)
        self.metrics: dict[str, int] = {}
        self.echo_to_logger = echo_to_logger

    def set_progress(
        self,
        current: int,
        total: int,
        stage: str = "",
        detail: str = "",
    ) -> None:
        self.progress.current = max(0, int(current))
        self.progress.total = max(0, int(total))
        if stage:
            self.progress.stage = stage
        self.progress.detail = detail

    def inc_metric(self, key: str, delta: int = 1) -> None:
        self.metrics[key] = self.metrics.get(key, 0) + delta

    def log(self, level: str, message: str) -> None:
        lvl = level.upper()
        entry = JobLogEntry(ts=_utc_now_iso(), level=lvl, message=message)
        self.logs.append(entry)
        if self.echo_to_logger:
            py_lvl = getattr(logging, lvl, logging.INFO)
            log.log(py_lvl, "[job:%s] %s", self.job_id, message)


class BaseJob(ABC):
    """Abstract base class for all runnable maintenance/batch jobs."""

    supports_dry_run: bool = False
    option_flags: list[dict[str, Any]] = []

    @property
    @abstractmethod
    def id(self) -> str:
        """Stable machine identifier (e.g. 'reorganize_media')."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable job title."""

    @property
    @abstractmethod
    def description(self) -> str:
        """Short description shown in WebUI and CLI."""

    @abstractmethod
    async def run(self, ctx: JobRunContext, *, dry_run: bool = False) -> dict[str, Any]:
        """Execute the job and return a summary dict."""


@dataclass
class _JobRuntimeState:
    status: str = "idle"  # "idle" | "running" | "completed" | "cancelled" | "failed"
    dry_run: bool = False
    trigger: str = "manual"  # "manual" | "schedule"
    started_at: str | None = None
    finished_at: str | None = None
    duration_sec: float | None = None
    summary: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    ctx: JobRunContext | None = None
    task: asyncio.Task[None] | None = None


class JobManager:
    """Registry and async background runner for BaseJob instances with optional SQLite persistence."""

    def __init__(
        self,
        state: Any = None,
        settings: Any = None,
        on_complete: Callable[[str, dict[str, Any], str], Awaitable[None]] | None = None,
    ) -> None:
        self._state = state
        self._settings = settings
        self._on_complete = on_complete
        self._jobs: dict[str, BaseJob] = {}
        self._states: dict[str, _JobRuntimeState] = {}

    def set_on_complete(
        self, cb: Callable[[str, dict[str, Any], str], Awaitable[None]] | None
    ) -> None:
        self._on_complete = cb

    def _load_persisted(self, job_id: str) -> _JobRuntimeState:
        st = _JobRuntimeState()
        if not self._state or not hasattr(self._state, "get_job_run"):
            return st
        try:
            saved = self._state.get_job_run(job_id)
        except Exception as exc:
            log.warning("Failed to load persisted job state for %s: %s", job_id, exc)
            return st
        if not saved:
            return st
        status = str(saved.get("status", "idle"))
        error = saved.get("error")
        if status == "running":
            status = "failed"
            error = "Interrupted by service restart"
        st.status = status
        st.dry_run = bool(saved.get("dry_run", False))
        st.started_at = saved.get("started_at")
        st.finished_at = saved.get("finished_at")
        st.duration_sec = saved.get("duration_sec")
        st.summary = saved.get("summary") if isinstance(saved.get("summary"), dict) else {}
        st.error = error
        ctx = JobRunContext(job_id=job_id, max_logs=1000, echo_to_logger=False)
        prog = saved.get("progress") if isinstance(saved.get("progress"), dict) else {}
        ctx.progress = JobProgress(
            current=int(prog.get("current", 0)),
            total=int(prog.get("total", 0)),
            stage=str(prog.get("stage", "")),
            detail=str(prog.get("detail", "")),
        )
        metrics = saved.get("metrics") if isinstance(saved.get("metrics"), dict) else {}
        ctx.metrics = {str(k): int(v) for k, v in metrics.items() if isinstance(v, (int, float))}
        for raw_log in saved.get("logs") or []:
            if isinstance(raw_log, dict):
                ctx.logs.append(
                    JobLogEntry(
                        ts=str(raw_log.get("ts", "")),
                        level=str(raw_log.get("level", "INFO")),
                        message=str(raw_log.get("message", "")),
                    )
                )
        st.ctx = ctx
        return st

    def _persist(self, job_id: str) -> None:
        if not self._state or not hasattr(self._state, "save_job_run"):
            return
        snap = self.snapshot_job(job_id, log_limit=1000)
        if not snap:
            return
        try:
            self._state.save_job_run(job_id, snap)
        except Exception as exc:
            log.warning("Failed to persist job state for %s: %s", job_id, exc)

    def register(self, job: BaseJob) -> None:
        self._jobs[job.id] = job
        if job.id not in self._states:
            self._states[job.id] = self._load_persisted(job.id)

    def get(self, job_id: str) -> BaseJob | None:
        return self._jobs.get(job_id)

    def snapshot_job(self, job_id: str, log_limit: int = 80) -> dict[str, Any] | None:
        job = self._jobs.get(job_id)
        if not job:
            return None
        st = self._states.setdefault(job_id, _JobRuntimeState())
        logs = [e.to_dict() for e in list(st.ctx.logs)[-log_limit:]] if st.ctx else []
        progress = st.ctx.progress.to_dict() if st.ctx else JobProgress().to_dict()
        metrics = dict(st.ctx.metrics) if st.ctx else {}
        schedule_dict: dict[str, Any] = {
            "enabled": False,
            "cron": "0 3 * * *",
            "notify_policy": "on_changes_or_error",
            "options": {},
        }
        next_run_iso: str | None = None
        if self._settings is not None and hasattr(self._settings, "get_job_schedule"):
            sched = self._settings.get_job_schedule(job.id)
            schedule_dict = sched.to_dict()
            if sched.enabled:
                nxt = next_cron_run(sched.cron)
                if nxt is not None:
                    next_run_iso = nxt.isoformat(timespec="seconds")
        return {
            "id": job.id,
            "name": job.name,
            "description": job.description,
            "supports_dry_run": job.supports_dry_run,
            "options": list(job.option_flags),
            "schedule": schedule_dict,
            "next_run_at": next_run_iso,
            "status": st.status,
            "dry_run": st.dry_run,
            "trigger": st.trigger,
            "started_at": st.started_at,
            "finished_at": st.finished_at,
            "duration_sec": st.duration_sec,
            "progress": progress,
            "metrics": metrics,
            "summary": st.summary,
            "error": st.error,
            "logs": logs,
        }

    def list_snapshots(self, log_limit: int = 80) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for jid in self._jobs:
            snap = self.snapshot_job(jid, log_limit=log_limit)
            if snap:
                out.append(snap)
        return out

    def start_job(
        self,
        job_id: str,
        *,
        dry_run: bool = False,
        options: dict[str, Any] | None = None,
        trigger: str = "manual",
    ) -> tuple[bool, str]:
        job = self._jobs.get(job_id)
        if not job:
            return False, f"Unknown job: {job_id}"
        st = self._states.setdefault(job_id, _JobRuntimeState())
        if st.status == "running" and st.task and not st.task.done():
            return False, f"Job '{job.name}' is already running"

        effective_dry_run = bool(dry_run) if job.supports_dry_run else False
        run_options = dict(options) if isinstance(options, dict) else {}
        accepts_options = "options" in inspect.signature(job.run).parameters
        ctx = JobRunContext(job_id=job.id, max_logs=1000, echo_to_logger=True)
        st.status = "running"
        st.dry_run = effective_dry_run
        st.trigger = trigger
        st.started_at = _utc_now_iso()
        st.finished_at = None
        st.duration_sec = None
        st.summary = {}
        st.error = None
        st.ctx = ctx

        t0 = time.monotonic()

        async def _runner() -> None:
            try:
                opt_note = f", options={run_options}" if run_options else ""
                trig_note = f", trigger={trigger}" if trigger != "manual" else ""
                ctx.log("INFO", f"Starting {job.name} (dry_run={effective_dry_run}{opt_note}{trig_note})")
                if accepts_options:
                    summary = await job.run(ctx, dry_run=effective_dry_run, options=run_options)  # type: ignore[call-arg]
                else:
                    summary = await job.run(ctx, dry_run=effective_dry_run)
                st.summary = summary if isinstance(summary, dict) else {}
                st.status = "completed"
                ctx.set_progress(ctx.progress.total, ctx.progress.total, stage="Done", detail="")
                ctx.log("INFO", f"Completed {job.name}")
            except asyncio.CancelledError:
                st.status = "cancelled"
                st.error = None
                ctx.set_progress(ctx.progress.current, ctx.progress.total, stage="Stopped", detail="")
                ctx.log("WARNING", f"Stopped {job.name} by user request")
            except Exception as exc:
                st.status = "failed"
                st.error = str(exc)
                ctx.set_progress(ctx.progress.current, ctx.progress.total, stage="Failed", detail="")
                ctx.log("ERROR", f"Failed {job.name}: {exc}")
            finally:
                st.finished_at = _utc_now_iso()
                st.duration_sec = round(time.monotonic() - t0, 2)
                self._persist(job.id)
                if self._on_complete and st.status in ("completed", "failed"):
                    snap = self.snapshot_job(job.id, log_limit=20)
                    if snap:
                        try:
                            await self._on_complete(job.id, snap, trigger)
                        except Exception as cb_exc:
                            log.warning("Job completion hook failed for %s: %s", job.id, cb_exc)

        self._persist(job.id)
        st.task = asyncio.create_task(_runner())
        return True, f"Started {job.name}"

    def stop_job(self, job_id: str) -> tuple[bool, str]:
        job = self._jobs.get(job_id)
        if not job:
            return False, f"Unknown job: {job_id}"
        st = self._states.get(job_id)
        if not st or st.status != "running" or not st.task or st.task.done():
            return False, f"Job '{job.name}' is not running"
        st.task.cancel()
        return True, f"Stopping {job.name}..."
