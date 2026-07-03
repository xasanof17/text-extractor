"""
Concurrency infrastructure for Telegram Text Extractor Bot.

Architecture:
- ProcessPoolExecutor with initializer that loads heavy models once per worker
- multiprocessing.Manager().dict() for cross-process progress and cancel signals
- asyncio.wait_for() for timeout enforcement
- Orphan reaper background task to clean up timed-out workers

⚠️ DB modules must NEVER be imported from worker processes.
   The db/__init__.py enforces this with a process check.
"""

import asyncio
import logging
import multiprocessing
import os
import time
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)

# Module-level pool and manager — initialized once in main process
_pool: Optional[ProcessPoolExecutor] = None
_manager: Optional[multiprocessing.managers.SyncManager] = None
_shared_state: Optional[Any] = None  # multiprocessing.Manager().dict() proxy

# Worker-process globals (set by _worker_init, only exist inside workers)
_worker_easyocr_reader = None
_worker_config: Optional[Dict[str, Any]] = None


class JobTimeoutError(Exception):
    """Raised when a pipeline job exceeds JOB_TIMEOUT_SECONDS."""
    pass


def _worker_init(config_dict: Dict[str, Any]) -> None:
    """
    Initializer called ONCE per worker process at pool startup.
    
    Loads all heavy models into process-global variables so they are NOT
    reloaded on every task — fixes the "singleton doesn't work in ProcessPoolExecutor"
    problem. EasyOCR model load is ~2-5s; we pay this cost once per worker.
    
    Args:
        config_dict: Plain serializable dict from Config.to_worker_dict()
    """
    global _worker_easyocr_reader, _worker_config

    pid = os.getpid()
    logger.info(f"Worker {pid}: initializing...")

    _worker_config = config_dict

    # Load EasyOCR model (Arabic + English)
    try:
        import easyocr
        _worker_easyocr_reader = easyocr.Reader(
            ["ar", "en"],
            gpu=False,  # CPU mode — safe on all environments
            verbose=False,
        )
        logger.info(f"Worker {pid}: EasyOCR model loaded (ar+en)")
    except Exception as e:
        logger.warning(f"Worker {pid}: EasyOCR failed to load: {e}. OCR fallback disabled.")
        _worker_easyocr_reader = None

    # Warm up Tesseract (ensures binary is found before first real job)
    try:
        import pytesseract
        from PIL import Image
        import numpy as np
        # Create a tiny test image to force-load Tesseract
        tiny_img = Image.fromarray(np.ones((10, 10), dtype=np.uint8) * 255)
        pytesseract.image_to_string(tiny_img)
        logger.info(f"Worker {pid}: Tesseract warmed up")
    except Exception as e:
        logger.warning(f"Worker {pid}: Tesseract warmup failed: {e}")

    logger.info(f"Worker {pid}: initialization complete")


def get_worker_easyocr_reader():
    """
    Get the EasyOCR reader initialized in this worker process.
    
    ⚠️ Must only be called from within a worker process.
    Raises RuntimeError if called from main process or if model failed to load.
    """
    # Detect if we're in the main process
    if _worker_config is None:
        raise RuntimeError(
            "get_worker_easyocr_reader() called outside a worker process. "
            "EasyOCR must only be used in ProcessPoolExecutor workers."
        )
    if _worker_easyocr_reader is None:
        raise RuntimeError(
            "EasyOCR model not available in this worker. Check startup logs."
        )
    return _worker_easyocr_reader


def get_worker_config() -> Dict[str, Any]:
    """Get the config dict available inside a worker process."""
    if _worker_config is None:
        raise RuntimeError("get_worker_config() called outside a worker process.")
    return _worker_config


def initialize_pool(config) -> None:
    """
    Initialize the ProcessPoolExecutor and multiprocessing Manager.
    Called once during bot startup in main.py.
    
    Args:
        config: Config object (Config.to_worker_dict() is passed to workers)
    """
    global _pool, _manager, _shared_state

    logger.info(f"Initializing ProcessPoolExecutor with {config.max_workers} workers...")

    _manager = multiprocessing.Manager()
    _shared_state = _manager.dict()

    _pool = ProcessPoolExecutor(
        max_workers=config.max_workers,
        initializer=_worker_init,
        initargs=(config.to_worker_dict(),),
    )

    logger.info("ProcessPoolExecutor initialized")


def get_shared_state() -> Any:
    """Get the multiprocessing-safe shared state dict."""
    if _shared_state is None:
        raise RuntimeError("Concurrency pool not initialized. Call initialize_pool() first.")
    return _shared_state


def get_pool() -> ProcessPoolExecutor:
    """Get the ProcessPoolExecutor instance."""
    if _pool is None:
        raise RuntimeError("Concurrency pool not initialized. Call initialize_pool() first.")
    return _pool


def shutdown_pool() -> None:
    """Gracefully shutdown the pool and manager."""
    global _pool, _manager, _shared_state
    if _pool:
        _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None
        logger.info("ProcessPoolExecutor shut down")
    if _manager:
        _manager.shutdown()
        _manager = None
        _shared_state = None
        logger.info("Multiprocessing Manager shut down")


async def run_in_executor(
    fn: Callable,
    *args: Any,
    timeout: Optional[int] = None,
) -> Any:
    """
    Run a CPU-bound function in the ProcessPoolExecutor.
    
    Args:
        fn: The pipeline function to run (must be picklable — module-level function)
        *args: Arguments to pass to fn (must all be picklable)
        timeout: Override timeout in seconds (uses config default if None)
    
    Returns:
        The function's return value
    
    Raises:
        JobTimeoutError: If execution exceeds timeout
        Exception: Any exception raised by fn is re-raised
    """
    pool = get_pool()
    loop = asyncio.get_running_loop()

    effective_timeout = timeout or (get_worker_config() or {}).get("job_timeout_seconds", 120)

    try:
        result = await asyncio.wait_for(
            loop.run_in_executor(pool, fn, *args),
            timeout=effective_timeout,
        )
        return result
    except asyncio.TimeoutError:
        raise JobTimeoutError(
            f"Job timed out after {effective_timeout} seconds. "
            "The orphan reaper will clean up the worker process."
        )


# ─────────────────────────────────────────────────────────────────────────────
# Orphan reaper
# ─────────────────────────────────────────────────────────────────────────────

async def orphan_reaper_task(config) -> None:
    """
    Background task that runs every 60 seconds and terminates any worker
    processes that have been running longer than JOB_TIMEOUT_SECONDS * 2.
    
    "Cancel" semantics:
    - asyncio.wait_for raises JobTimeoutError → main coroutine stops waiting
    - The underlying OS process may still be running (Python can't kill it from wait_for)
    - This reaper detects and terminates those orphaned workers
    
    Users are told: "Your job has been cancelled. Processing will stop shortly."
    """
    job_timeout = config.job_timeout_seconds
    max_allowed_seconds = job_timeout * 2

    logger.info(f"Orphan reaper started (checks every 60s, kills after {max_allowed_seconds}s)")

    while True:
        try:
            await asyncio.sleep(60)
            _reap_orphans(max_allowed_seconds)
        except asyncio.CancelledError:
            logger.info("Orphan reaper task cancelled")
            break
        except Exception as e:
            logger.error(f"Orphan reaper error: {e}", exc_info=True)


def _reap_orphans(max_allowed_seconds: int) -> None:
    """
    Check all worker processes and terminate any that have been running too long.
    Called from the reaper coroutine.
    """
    pool = get_pool()
    if not hasattr(pool, "_processes"):
        return

    now = time.time()
    reaped = 0

    for pid, process in list(pool._processes.items()):
        if process.is_alive():
            # Check process start time using /proc on Linux or psutil on Windows
            try:
                start_time = _get_process_start_time(pid)
                if start_time and (now - start_time) > max_allowed_seconds:
                    logger.warning(
                        f"Orphan reaper: terminating worker PID {pid} "
                        f"(running {now - start_time:.0f}s > limit {max_allowed_seconds}s)"
                    )
                    process.terminate()
                    reaped += 1
            except Exception as e:
                logger.debug(f"Could not check process {pid}: {e}")

    if reaped:
        logger.info(f"Orphan reaper: terminated {reaped} stuck worker(s)")


def _get_process_start_time(pid: int) -> Optional[float]:
    """Get process start time in seconds since epoch."""
    try:
        import psutil
        p = psutil.Process(pid)
        return p.create_time()
    except ImportError:
        pass

    # Linux fallback: read /proc/<pid>/stat
    try:
        with open(f"/proc/{pid}/stat") as f:
            stat = f.read().split()
        # Field 22 (0-indexed 21) is starttime in clock ticks since boot
        import os
        boot_time_path = "/proc/stat"
        clk_tck = os.sysconf("SC_CLK_TCK")
        starttime_ticks = int(stat[21])
        with open(boot_time_path) as f:
            for line in f:
                if line.startswith("btime"):
                    boot_time = int(line.split()[1])
                    break
            else:
                return None
        return boot_time + (starttime_ticks / clk_tck)
    except Exception:
        return None
