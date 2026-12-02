"""Domain logic of fakenodo: a fake of the Zenodo deposition API.

It reproduces only the Zenodo rules uvlhub depends on:

* A deposition starts as a draft (``state="unsubmitted"``) without a DOI.
* Publishing needs at least one file and mints a DOI. The first publication
  also fixes the *concept DOI* shared by every version of the record.
* Editing metadata never mints a DOI: a published deposition keeps its own.
* Files of a published deposition cannot change. ``newversion`` opens a draft
  that copies the latest version; publishing it mints a new DOI under the same
  concept DOI, and is refused while its files are the same as the previous
  version's, because a version that only changes metadata is just an edit.

DOIs are deterministic: ``10.5281/fakenodo.<id>`` for a version and
``10.5281/fakenodo.<conceptrecid>`` for the concept, like Zenodo's
``10.5281/zenodo.<id>``.
"""

import hashlib
import uuid
from datetime import datetime, timezone

from app.features.fakenodo.repositories import FakenodoRepository

DOI_PREFIX = "10.5281/fakenodo"

DRAFT = "unsubmitted"
PUBLISHED = "done"


class FakenodoError(Exception):
    """A request fakenodo refuses, with the HTTP status Zenodo would answer."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def build_doi(record_id: int) -> str:
    return f"{DOI_PREFIX}.{record_id}"


def file_signature(deposition: dict) -> list[tuple[str, str]]:
    """What decides whether two versions hold the same files: names and checksums."""
    return sorted((f["filename"], f["checksum"]) for f in deposition["files"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FakenodoService:
    def __init__(self, repository: FakenodoRepository | None = None):
        self.repository = repository or FakenodoRepository()

    # ── queries ─────────────────────────────────────────────────────────
    def list_depositions(self) -> list[dict]:
        return self.repository.all()

    def get_deposition(self, deposition_id: int) -> dict:
        deposition = self.repository.get(deposition_id)
        if deposition is None:
            raise FakenodoError(404, f"Deposition {deposition_id} not found")
        return deposition

    def list_versions(self, conceptrecid: int) -> list[dict]:
        """Published versions of a record, oldest first."""
        return [d for d in self.repository.all() if d["conceptrecid"] == conceptrecid and d["state"] == PUBLISHED]

    def latest_draft(self, conceptrecid: int) -> dict | None:
        drafts = [d for d in self.repository.all() if d["conceptrecid"] == conceptrecid and d["state"] == DRAFT]
        return drafts[-1] if drafts else None

    # ── actions ─────────────────────────────────────────────────────────
    def create_deposition(self, metadata: dict | None = None) -> dict:
        metadata = self._validated_metadata(metadata if metadata is not None else {})
        with self.repository.lock:
            conceptrecid = self.repository.next_id()
            deposition_id = self.repository.next_id()
            now = _now()
            deposition = {
                "id": deposition_id,
                "conceptrecid": conceptrecid,
                "doi": None,
                "conceptdoi": None,
                "state": DRAFT,
                "submitted": False,
                "version": 1,
                "parent_id": None,
                "metadata": metadata,
                "files": [],
                "created": now,
                "modified": now,
                "published": None,
            }
            return self.repository.save(deposition)

    def update_metadata(self, deposition_id: int, metadata) -> dict:
        """Replace the metadata. Never touches the DOI, published or not."""
        metadata = self._validated_metadata(metadata)
        with self.repository.lock:
            deposition = self.get_deposition(deposition_id)
            deposition["metadata"] = metadata
            deposition["modified"] = _now()
            return self.repository.save(deposition)

    def add_file(self, deposition_id: int, filename: str, content: bytes) -> dict:
        if not filename:
            raise FakenodoError(400, "A file name is required")
        with self.repository.lock:
            deposition = self.get_deposition(deposition_id)
            self._ensure_draft(deposition, "add files to")
            if any(f["filename"] == filename for f in deposition["files"]):
                raise FakenodoError(400, f"A file named '{filename}' already exists in this deposition")
            file = {
                "id": uuid.uuid4().hex,
                "filename": filename,
                "filesize": len(content),
                "checksum": hashlib.md5(content).hexdigest(),
            }
            deposition["files"].append(file)
            deposition["modified"] = _now()
            self.repository.save(deposition)
            return file

    def delete_file(self, deposition_id: int, file_id: str) -> None:
        with self.repository.lock:
            deposition = self.get_deposition(deposition_id)
            self._ensure_draft(deposition, "delete files from")
            remaining = [f for f in deposition["files"] if f["id"] != file_id]
            if len(remaining) == len(deposition["files"]):
                raise FakenodoError(404, f"File {file_id} not found in deposition {deposition_id}")
            deposition["files"] = remaining
            deposition["modified"] = _now()
            self.repository.save(deposition)

    def publish(self, deposition_id: int) -> dict:
        with self.repository.lock:
            deposition = self.get_deposition(deposition_id)
            if deposition["state"] == PUBLISHED:
                raise FakenodoError(400, f"Deposition {deposition_id} is already published")
            if not deposition["files"]:
                raise FakenodoError(400, "Minimum one file must be provided to publish")
            if deposition["parent_id"] is not None:
                previous = self.get_deposition(deposition["parent_id"])
                if file_signature(deposition) == file_signature(previous):
                    raise FakenodoError(
                        400,
                        "The files are the same as in the previous version: a new version (and a new DOI) "
                        "is only minted when files change. To change only metadata, edit the published "
                        "deposition instead.",
                    )

            now = _now()
            deposition["doi"] = build_doi(deposition["id"])
            deposition["conceptdoi"] = build_doi(deposition["conceptrecid"])
            deposition["state"] = PUBLISHED
            deposition["submitted"] = True
            deposition["published"] = now
            deposition["modified"] = now
            return self.repository.save(deposition)

    def new_version(self, deposition_id: int) -> tuple[dict, dict]:
        """Open a draft for the next version of a published record.

        Returns ``(deposition, draft)``. As in Zenodo, a record has at most one
        open draft: asking again returns the existing one.
        """
        with self.repository.lock:
            deposition = self.get_deposition(deposition_id)
            if deposition["state"] != PUBLISHED:
                raise FakenodoError(400, "Only published depositions can get a new version; publish it first")

            existing = self.latest_draft(deposition["conceptrecid"])
            if existing is not None:
                return deposition, existing

            latest = self.list_versions(deposition["conceptrecid"])[-1]
            now = _now()
            draft = {
                "id": self.repository.next_id(),
                "conceptrecid": latest["conceptrecid"],
                "doi": None,
                "conceptdoi": latest["conceptdoi"],
                "state": DRAFT,
                "submitted": False,
                "version": latest["version"] + 1,
                "parent_id": latest["id"],
                "metadata": dict(latest["metadata"]),
                # Each version owns its files, as in Zenodo, so they get fresh ids.
                "files": [{**f, "id": uuid.uuid4().hex} for f in latest["files"]],
                "created": now,
                "modified": now,
                "published": None,
            }
            self.repository.save(draft)
            return deposition, draft

    def delete_deposition(self, deposition_id: int) -> None:
        with self.repository.lock:
            deposition = self.get_deposition(deposition_id)
            if deposition["state"] == PUBLISHED:
                raise FakenodoError(403, "Published depositions cannot be deleted")
            self.repository.delete(deposition_id)

    # ── helpers ─────────────────────────────────────────────────────────
    @staticmethod
    def _validated_metadata(metadata) -> dict:
        if not isinstance(metadata, dict):
            raise FakenodoError(400, "'metadata' must be a JSON object")
        return dict(metadata)

    @staticmethod
    def _ensure_draft(deposition: dict, action: str) -> None:
        if deposition["state"] == PUBLISHED:
            raise FakenodoError(
                400,
                f"Cannot {action} a published deposition; create a new version with actions/newversion",
            )
