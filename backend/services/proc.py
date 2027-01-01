"""Run external programs safely: argument lists only, cancellable, whole process tree killed."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from backend.errors import Cancelled

_active: set[subprocess.Popen] = set()
_active_lock = threading.Lock()


class CancelToken:
    """Asks a probe function (usually a database check) whether the user pressed Cancel.

    The probe is called at most every `interval` seconds so polling stays cheap.
    """

    def __init__(self, probe: Optional[Callable[[], bool]] = None, interval: float = 0.5):
        self._probe = probe
        self._interval = interval
        self._last = 0.0
        self._flag = threading.Event()

    def set(self) -> None:
        self._flag.set()

    @property
    def cancelled(self) -> bool:
        if self._flag.is_set():
            return True
        if self._probe is not None and time.monotonic() - self._last >= self._interval:
            self._last = time.monotonic()
            if self._probe():
                self._flag.set()
        return self._flag.is_set()

    def check(self) -> None:
        if self.cancelled:
            raise Cancelled()


NEVER = CancelToken()


@dataclass
class ProcResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    lines: list[str] = field(default_factory=list)


def _popen_kwargs() -> dict:
    # On Windows the children share the console, so closing the window stops them too.
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def take_stdin() -> int:
    """Keep the pipe from the program that started us for ourselves, and give fd 0 an empty input instead.

    Programs we start (ffmpeg, and any a library starts) would otherwise share this pipe. On
    Windows, while we wait on it, a program sharing it hangs as it starts up."""
    pipe = os.dup(sys.stdin.fileno())  # a private copy; Python doesn't pass it on to children
    empty = os.open(os.devnull, os.O_RDONLY)
    os.dup2(empty, 0)  # on Windows this also changes the process's standard input handle
    os.close(empty)
    return pipe


def wait_for_pipe_close(pipe: int) -> None:
    """Return when the program at the other end of the pipe closes it or goes away."""
    try:
        while os.read(pipe, 4096):  # returns b"" when the other end closes the pipe or dies
            pass
    except Exception:
        pass


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        else:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()


def kill_all() -> None:
    """Stop every program this process started (used on shutdown and cancel)."""
    with _active_lock:
        procs = list(_active)
    for p in procs:
        kill_tree(p)


def exit_now(code: int = 0) -> None:
    """Leave now, once our own cleanup is done. A normal exit also waits for every library thread pool to finish,
    and a model download (Hugging Face downloads through one) can take minutes, or sleep through a rate limit,
    which would keep ClipMaker running after it was asked to stop. Our own threads are all daemons, and work
    that's cut short is picked up again at the next start (jobs are marked interrupted, downloads resume)."""
    import logging

    logging.shutdown()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError, AttributeError):
            pass
    os._exit(code)


def run(
    cmd: list[str],
    *,
    cwd: Optional[Path] = None,
    cancel: CancelToken = NEVER,
    on_stdout_line: Optional[Callable[[str], None]] = None,
    on_stderr_line: Optional[Callable[[str], None]] = None,
    env: Optional[dict] = None,
    timeout: Optional[float] = None,
    keep_lines: int = 200,
) -> ProcResult:
    """Run a program, stream its output line by line, and stop it when cancelled."""
    if not isinstance(cmd, list) or not all(isinstance(c, str) for c in cmd):
        raise TypeError("commands must be a list of strings")
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        **_popen_kwargs(),
    )
    with _active_lock:
        _active.add(proc)
    out_tail: deque[str] = deque(maxlen=keep_lines)
    err_tail: deque[str] = deque(maxlen=keep_lines)

    def pump(stream, tail: deque, callback):
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            # progress bars rewrite one line with \r; keep the latest part
            for part in line.split("\r"):
                if not part:
                    continue
                tail.append(part)
                if callback:
                    try:
                        callback(part)
                    except Exception:  # a bad progress callback must never kill the job
                        pass
        stream.close()

    t_out = threading.Thread(target=pump, args=(proc.stdout, out_tail, on_stdout_line), daemon=True)
    t_err = threading.Thread(target=pump, args=(proc.stderr, err_tail, on_stderr_line), daemon=True)
    t_out.start()
    t_err.start()
    started = time.monotonic()
    try:
        while proc.poll() is None:
            if cancel.cancelled:
                kill_tree(proc)
                raise Cancelled()
            if timeout is not None and time.monotonic() - started > timeout:
                kill_tree(proc)
                raise TimeoutError(f"{Path(cmd[0]).name} took longer than {timeout:.0f}s")
            time.sleep(0.1)
    finally:
        with _active_lock:
            _active.discard(proc)
        t_out.join(timeout=5)
        t_err.join(timeout=5)
    return ProcResult(proc.returncode, "\n".join(out_tail), "\n".join(err_tail), list(out_tail))


def python_executable() -> str:
    return sys.executable


def venv_bin_dir() -> Path:
    return Path(sys.executable).parent
