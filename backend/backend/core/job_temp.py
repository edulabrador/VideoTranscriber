"""Temporary media stay owned from the first upload byte through queueing and export."""

import logging
import os
import shutil
from pathlib import Path

from filelock import FileLock, Timeout

logger = logging.getLogger(__name__)


class JobTemp:
    def __init__(self, path: Path) -> None:
        self.path = path
        # Acquire before mkdir, not inside the directory: startup must never see
        # a live directory without its lock. Upload and worker use different threads.
        self._lock = FileLock(
            path.with_name(f".{path.name}.lock"), timeout=0, thread_local=False,
        )

    def create(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock.acquire()
        try:
            self.path.mkdir()
        except BaseException:
            self.release()
            raise

    def release(self) -> None:
        if not self._lock.is_locked:
            return
        try:
            # Windows removes the sidecar on release. On Unix retire the name
            # while we still hold the lock and have finished accessing the folder.
            if os.name == "posix":
                Path(self._lock.lock_file).unlink(missing_ok=True)
        except OSError:
            logger.warning("No se pudo retirar el bloqueo de %s", self.path.name)
        finally:
            self._lock.release()

    def cleanup(self) -> bool:
        if not self._lock.is_locked:
            return False
        try:
            shutil.rmtree(self.path)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            logger.warning("No se pudieron eliminar los temporales de %s", self.path.name)
            return False
        finally:
            self.release()

    def remove_if_inactive(self) -> bool:
        try:
            self._lock.acquire()
        except Timeout:
            return False  # Still owned by a CLI job or another API process.
        except OSError:
            logger.warning("No se pudo comprobar el bloqueo de %s", self.path.name)
            return False
        return self.cleanup()
