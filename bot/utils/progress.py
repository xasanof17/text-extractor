"""
Progress message management and cancel token registry.

Progress crosses the process boundary via multiprocessing.Manager().dict():
- Worker writes: shared_state[job_id] = {"page": N, "total": M, "cancelled": False}
- Main process reads: polls every ~1s, edits the Telegram message

Cancel:
- User runs /cancel → sets shared_state[job_id]["cancelled"] = True
- Worker checks this flag between pages/chunks
- asyncio.wait_for CancelledError stops the main coroutine
- Orphan reaper terminates any still-running worker later
"""

import asyncio
import logging
from typing import Any, Dict, Optional

from telegram import Message

logger = logging.getLogger(__name__)

# Maps user_id → active job_id (so /cancel knows which job to cancel)
_active_jobs: Dict[int, str] = {}


def register_job(user_id: int, job_id: str, shared_state: Any) -> None:
    """Register an active job for a user."""
    _active_jobs[user_id] = job_id
    shared_state[job_id] = {"page": 0, "total": 0, "cancelled": False, "done": False}


def unregister_job(user_id: int) -> None:
    """Remove a user's active job registration."""
    _active_jobs.pop(user_id, None)


def get_active_job(user_id: int) -> Optional[str]:
    """Get the active job_id for a user, or None."""
    return _active_jobs.get(user_id)


def cancel_job(user_id: int, shared_state: Any) -> bool:
    """
    Set the cancel flag for a user's active job.
    Returns True if a job was cancelled, False if no active job.
    """
    job_id = _active_jobs.get(user_id)
    if job_id and job_id in shared_state:
        state = dict(shared_state[job_id])
        state["cancelled"] = True
        shared_state[job_id] = state
        logger.info(f"Cancel flag set for job {job_id} (user {user_id})")
        return True
    return False


class ProgressMessage:
    """
    Manages an in-place progress message in Telegram.
    
    The main-process poller task reads shared_state[job_id] and calls
    update() to edit the message in Telegram.
    """

    def __init__(self, message: Message, job_id: str, shared_state: Any) -> None:
        self.message = message
        self.job_id = job_id
        self.shared_state = shared_state
        self._last_text: Optional[str] = None
        self._poller_task: Optional[asyncio.Task] = None

    async def update(self, text: str) -> None:
        """Edit the Telegram message in-place if text has changed."""
        if text == self._last_text:
            return
        try:
            await self.message.edit_text(text)
            self._last_text = text
        except Exception as e:
            # Telegram throttles edits — log quietly and continue
            logger.debug(f"Progress message edit failed (likely throttled): {e}")

    def start_poller(self) -> None:
        """Start the background polling task that edits the message."""
        self._poller_task = asyncio.create_task(self._poll_loop())

    def stop_poller(self) -> None:
        """Stop the background polling task."""
        if self._poller_task and not self._poller_task.done():
            self._poller_task.cancel()

    async def _poll_loop(self) -> None:
        """Poll shared_state every 1s and update the message."""
        while True:
            try:
                await asyncio.sleep(1)

                if self.job_id not in self.shared_state:
                    break

                state = dict(self.shared_state[self.job_id])

                if state.get("done"):
                    break

                page = state.get("page", 0)
                total = state.get("total", 0)

                if total > 1:
                    text = f"⏳ Processing page {page}/{total}..."
                else:
                    text = "⏳ Processing..."

                await self.update(text)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Progress poller error: {e}")
                break
