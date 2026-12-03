"""Storage for fakenodo depositions.

fakenodo deliberately keeps its state out of the application database: it
stands in for an external service, so it needs no model, no migration and no
seeder. Depositions live either in memory (tests) or in a small JSON file
(development), so they survive the dev server's auto-reload and are shared by
every worker reading the same file.
"""

import copy
import json
import logging
import os
import threading

logger = logging.getLogger(__name__)


def _empty_state() -> dict:
    return {"last_id": 0, "depositions": {}}


class FakenodoRepository:
    """Keeps depositions as plain dicts, keyed by their id.

    ``storage_path=None`` keeps everything in memory. Otherwise the whole state
    is read from and written back to that JSON file on every operation; it is a
    development tool handling a handful of records, so simplicity wins over
    speed. Callers that chain several operations hold :attr:`lock` around them.
    """

    def __init__(self, storage_path: str | None = None):
        self.storage_path = storage_path
        self.lock = threading.RLock()
        self._memory = _empty_state()

    # ── raw state ───────────────────────────────────────────────────────
    def _read(self) -> dict:
        if not self.storage_path:
            return self._memory
        try:
            with open(self.storage_path, encoding="utf-8") as fh:
                return json.load(fh)
        except FileNotFoundError:
            return _empty_state()
        except (json.JSONDecodeError, OSError) as exc:
            # A broken file would otherwise make every fakenodo call fail until
            # someone deletes it by hand; start over instead and say so.
            logger.warning("fakenodo storage %s is unreadable (%s); starting empty", self.storage_path, exc)
            return _empty_state()

    def _write(self, state: dict) -> None:
        if not self.storage_path:
            self._memory = state
            return
        directory = os.path.dirname(self.storage_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp_path = f"{self.storage_path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)
        # Atomic on POSIX and Windows: a reader never sees a half-written file.
        os.replace(tmp_path, self.storage_path)

    # ── operations ──────────────────────────────────────────────────────
    def next_id(self) -> int:
        """Reserve the next numeric id (shared by depositions and concepts, like Zenodo)."""
        with self.lock:
            state = self._read()
            state["last_id"] += 1
            self._write(state)
            return state["last_id"]

    def get(self, deposition_id: int) -> dict | None:
        with self.lock:
            deposition = self._read()["depositions"].get(str(deposition_id))
            return copy.deepcopy(deposition)

    def all(self) -> list[dict]:
        with self.lock:
            depositions = self._read()["depositions"].values()
            return [copy.deepcopy(d) for d in sorted(depositions, key=lambda d: d["id"])]

    def save(self, deposition: dict) -> dict:
        with self.lock:
            state = self._read()
            state["depositions"][str(deposition["id"])] = copy.deepcopy(deposition)
            self._write(state)
            return deposition

    def delete(self, deposition_id: int) -> bool:
        with self.lock:
            state = self._read()
            removed = state["depositions"].pop(str(deposition_id), None)
            if removed is None:
                return False
            self._write(state)
            return True

    def clear(self) -> None:
        with self.lock:
            self._write(_empty_state())
