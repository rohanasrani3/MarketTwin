"""Runs one analysis at a time in the background, so the page can show progress.

An analysis takes a minute or two, longer than a browser request should stay open. One at a time
also stops a double click from spending credits twice.
"""

import logging
import threading
from collections.abc import Callable
from typing import Literal

from .agents.llm import LLMError
from .contracts import Case, Strict
from .service import OnStep


class Job(Strict):
    id: int
    state: Literal["running", "done", "failed"] = "running"
    step: str = "starting"
    case_id: str | None = None
    error: str | None = None


class Busy(RuntimeError):
    pass


class Jobs:
    def __init__(self):
        self._lock = threading.Lock()
        self._jobs: dict[int, Job] = {}

    def start(self, work: Callable[[OnStep], Case]) -> Job:
        with self._lock:
            if any(j.state == "running" for j in self._jobs.values()):
                raise Busy("An analysis is already running. Wait for it to finish.")
            job = Job(id=len(self._jobs) + 1)
            self._jobs[job.id] = job
        threading.Thread(target=self._run, args=(job, work), daemon=True).start()
        return job

    def get(self, job_id: int) -> Job:
        return self._jobs[job_id]

    @staticmethod
    def _run(job: Job, work: Callable[[OnStep], Case]) -> None:
        def on_step(role: str) -> None:
            job.step = role

        try:
            job.case_id = work(on_step).scenario.id
            job.state = "done"
        except LLMError as e:
            job.error = str(e)
            job.state = "failed"
        except Exception:
            logging.exception("analysis failed")
            job.error = "Something went wrong. The server log has the details."
            job.state = "failed"
