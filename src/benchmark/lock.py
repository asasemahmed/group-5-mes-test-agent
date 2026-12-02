"""One runner per experiment folder (design section 6.8, "Lock").

The lock is the operating system's own file lock (through `filelock`): it is held for the
runner's lifetime and released by the system when the owner dies, so there is no stale lock
that two starters could take over at the same time.
"""

from pathlib import Path

from filelock import FileLock, Timeout

LOCK_FILE = "experiment.lock"


class LockedError(RuntimeError):
    pass


class ExperimentLock:
    def __init__(self, folder: Path):
        Path(folder).mkdir(parents=True, exist_ok=True)
        self._lock = FileLock(str(Path(folder) / LOCK_FILE))

    def __enter__(self) -> "ExperimentLock":
        try:
            self._lock.acquire(timeout=0)
        except Timeout:
            raise LockedError("another runner is already working on this experiment folder") from None
        return self

    def __exit__(self, *exc) -> None:
        self._lock.release()
