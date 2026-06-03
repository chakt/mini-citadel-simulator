from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass, asdict
from typing import Any, Callable, Optional


class RateLimiter:
    def __init__(self, max_calls: int = 5, period_seconds: int = 60) -> None:
        self.max_calls = max_calls
        self.period_seconds = period_seconds
        self._lock = threading.Lock()
        self._call_times: list[float] = []
        self.paused_due_to_429 = False
        self.pause_until = 0.0

    def wait_for_slot(self) -> None:
        while True:
            with self._lock:
                now = time.time()
                self._call_times = [t for t in self._call_times if now - t < self.period_seconds]
                if self.paused_due_to_429 and now < self.pause_until:
                    sleep_for = max(0.5, self.pause_until - now)
                elif len(self._call_times) < self.max_calls:
                    self._call_times.append(now)
                    return
                else:
                    oldest = min(self._call_times)
                    sleep_for = max(0.5, self.period_seconds - (now - oldest))
            time.sleep(min(sleep_for, 5.0))

    def pause_after_429(self, seconds: int = 60) -> None:
        with self._lock:
            self.paused_due_to_429 = True
            self.pause_until = time.time() + seconds

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            self._call_times = [t for t in self._call_times if now - t < self.period_seconds]
            if self.paused_due_to_429 and now >= self.pause_until:
                self.paused_due_to_429 = False
            seconds_until = 0.0
            if len(self._call_times) >= self.max_calls:
                seconds_until = max(0.0, self.period_seconds - (now - min(self._call_times)))
            if self.paused_due_to_429:
                seconds_until = max(seconds_until, self.pause_until - now)
            return {
                "max_calls": self.max_calls,
                "period_seconds": self.period_seconds,
                "calls_used_in_window": len(self._call_times),
                "calls_available_now": max(0, self.max_calls - len(self._call_times)),
                "seconds_until_next_slot": round(seconds_until, 2),
                "paused_due_to_429": self.paused_due_to_429,
            }


@dataclass
class ApiTask:
    task_id: int
    name: str
    status: str = "queued"
    created_at: float = 0.0
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    cancel_requested: bool = False
    error: Optional[str] = None
    result: Any = None

    def public(self) -> dict[str, Any]:
        now = time.time()
        return {
            "task_id": self.task_id,
            "name": self.name,
            "status": self.status,
            "age_seconds": round(now - self.created_at, 2),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "cancel_requested": self.cancel_requested,
            "error": self.error,
        }


class ApiQueueManager:
    def __init__(self, rate_limiter: RateLimiter) -> None:
        self.rate_limiter = rate_limiter
        self._counter = itertools.count(1)
        self._tasks: dict[int, ApiTask] = {}
        self._lock = threading.Lock()

    def submit(self, name: str, func: Callable[[], Any]) -> ApiTask:
        task = ApiTask(task_id=next(self._counter), name=name, created_at=time.time())
        with self._lock:
            self._tasks[task.task_id] = task
        thread = threading.Thread(target=self._run_task, args=(task.task_id, func), daemon=True)
        thread.start()
        return task

    def submit_and_wait(self, name: str, func: Callable[[], Any]) -> Any:
        task = self.submit(name, func)
        return self.wait_for_result(task.task_id)

    def _run_task(self, task_id: int, func: Callable[[], Any]) -> None:
        with self._lock:
            task = self._tasks[task_id]
            task.status = "waiting_for_rate_limit"
        self.rate_limiter.wait_for_slot()
        with self._lock:
            task = self._tasks[task_id]
            if task.cancel_requested:
                task.status = "cancelled"
                task.finished_at = time.time()
                return
            task.status = "running"
            task.started_at = time.time()
        try:
            result = func()
            with self._lock:
                task = self._tasks[task_id]
                task.result = result
                task.status = "completed"
                task.finished_at = time.time()
        except Exception as exc:
            with self._lock:
                task = self._tasks[task_id]
                task.error = str(exc)
                task.status = "failed"
                task.finished_at = time.time()

    def wait_for_result(self, task_id: int, poll_seconds: float = 0.25) -> Any:
        while True:
            with self._lock:
                task = self._tasks[task_id]
                if task.status == "completed":
                    return task.result
                if task.status == "failed":
                    raise RuntimeError(task.error or "API task failed")
                if task.status == "cancelled":
                    raise RuntimeError("API task cancelled")
            time.sleep(poll_seconds)

    def cancel(self, task_id: int) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False
            if task.status in {"queued", "waiting_for_rate_limit"}:
                task.cancel_requested = True
                task.status = "cancelled"
                task.finished_at = time.time()
                return True
            task.cancel_requested = True
            return False

    def cancel_all_queued(self) -> int:
        count = 0
        with self._lock:
            for task in self._tasks.values():
                if task.status in {"queued", "waiting_for_rate_limit"}:
                    task.cancel_requested = True
                    task.status = "cancelled"
                    task.finished_at = time.time()
                    count += 1
        return count

    def snapshot(
        self,
        include_completed: bool = False,
        ui_policy: bool = False,
        completed_ttl_seconds: float = 5.0,
        failed_ttl_seconds: float = 300.0,
    ) -> dict[str, Any]:
        """
        Return queue status.

        ui_policy=True makes this a live operational queue:
        - queued / waiting_for_rate_limit / running: show
        - completed: show briefly, then hide
        - failed: show for a few minutes, then hide
        - cancelled: hide immediately

        Summary still counts all tasks so users can see totals.
        """
        with self._lock:
            tasks = list(self._tasks.values())
        now = time.time()
        summary = {k: 0 for k in ["queued", "waiting_for_rate_limit", "running", "completed", "failed", "cancelled"]}
        public = []
        for task in tasks:
            summary[task.status] = summary.get(task.status, 0) + 1

            visible = include_completed or task.status not in {"completed", "cancelled"}
            if ui_policy:
                if task.status in {"queued", "waiting_for_rate_limit", "running"}:
                    visible = True
                elif task.status == "completed":
                    visible = bool(task.finished_at and now - task.finished_at <= completed_ttl_seconds)
                elif task.status == "failed":
                    visible = bool(task.finished_at and now - task.finished_at <= failed_ttl_seconds)
                elif task.status == "cancelled":
                    visible = False

            if visible:
                row = task.public()
                if task.finished_at:
                    row["finished_age_seconds"] = round(now - task.finished_at, 2)
                public.append(row)
        public.sort(key=lambda row: row["task_id"])
        return {"summary": summary, "rate_limit": self.rate_limiter.snapshot(), "tasks": public}
