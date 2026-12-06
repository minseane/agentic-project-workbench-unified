"""Immutable, project-scoped recovery records with file hash verification."""
from contextlib import nullcontext
from dataclasses import asdict
from datetime import datetime, timezone
import os
import re
import stat
from uuid import uuid4

from .orchestration import FileEvidence, _sequence
from .paths import _safe_link_count
from .projects import (
    PROJECTS, LIFECYCLE_LOCK, _LOCK_SEAL, WorkspaceLockToken, _no_authorization_required, evidence_path, file_hash,
    memory_pointer, read_data, record_hash, safe_text, slug, workspace_lock, write_data,
)

BASE = "state/checkpoints"
LOCK = "state/.checkpoint.lock"
CHECKPOINT_ID = re.compile(r"[0-9]{8}-[a-f0-9]{32}\Z")
CHECKPOINT_FIELDS = {
    "schema_version", "project_id", "scope_id", "checkpoint_id", "timestamp",
    "task_id", "work_package_id", "pending", "completed", "blocked", "summary",
    "memory_pointers", "files", "previous_hash", "hash",
}


def _items(task_id, work_package_id, pending, completed, blocked, summary, memory_pointers):
    pending, completed, blocked = (_sequence(values, slug) for values in (pending, completed, blocked))
    if len(set(pending + completed + blocked)) != len(pending + completed + blocked):
        raise ValueError("work ID appears in multiple checkpoint states")
    safe_text(summary)
    if summary.lstrip().startswith(("{", "[")):
        raise ValueError("checkpoint summary must be prose")
    return {
        "task_id": slug(task_id) if task_id is not None else None,
        "work_package_id": slug(work_package_id) if work_package_id is not None else None,
        "pending": list(pending), "completed": list(completed), "blocked": list(blocked),
        "summary": summary,
        "memory_pointers": list(_sequence(memory_pointers, memory_pointer)),
    }


class CheckpointStore:
    """Persist summary and content hashes. Resume performs no writes."""

    def __init__(self, factory, project_id, *, authorize=_no_authorization_required,
                 authorize_read=_no_authorization_required):
        self.factory = factory
        self.project_id = factory.validate(project_id).project_id
        self.authorize = authorize
        self.authorize_read = authorize_read
        self.prefix = f"{factory.projects_dir}/{project_id}"

    def _path(self, name):
        return self.factory.resolve_project_path(self.project_id, name)

    def _chain(self, scope_id, *, through=None):
        folder = f"{BASE}/{scope_id}"
        self.authorize_read(f"{self.prefix}/{folder}")
        try:
            names = sorted(path.name for path in self._path(folder).iterdir()
                           if path.name.endswith(".json"))
        except FileNotFoundError:
            names = []
        previous = None
        for index, name in enumerate(names, 1):
            checkpoint = name.removesuffix(".json")
            if not CHECKPOINT_ID.fullmatch(checkpoint) or not checkpoint.startswith(f"{index:08d}-"):
                raise ValueError("invalid checkpoint sequence")
            self.authorize_read(f"{self.prefix}/{folder}/{name}")
            entry = read_data(self._path(f"{folder}/{name}"))
            if (not isinstance(entry, dict) or entry.keys() != CHECKPOINT_FIELDS
                    or type(entry["schema_version"]) is not int or entry["schema_version"] != 1
                    or entry["project_id"] != self.project_id or entry["scope_id"] != scope_id
                    or entry["checkpoint_id"] != checkpoint or entry["previous_hash"] != previous
                    or entry["hash"] != record_hash({key: value for key, value in entry.items() if key != "hash"})):
                raise ValueError("checkpoint identity or chain integrity mismatch")
            _items(*(entry[key] for key in (
                "task_id", "work_package_id", "pending", "completed", "blocked", "summary", "memory_pointers"
            )))
            timestamp = datetime.fromisoformat(entry["timestamp"])
            if timestamp.utcoffset() != timezone.utc.utcoffset(None) or not isinstance(entry["files"], list):
                raise ValueError("invalid checkpoint timestamp or evidence")
            paths = [FileEvidence.from_dict(row).path for row in entry["files"]]
            _sequence(paths, evidence_path)
            if len({path.casefold() for path in paths}) != len(paths):
                raise ValueError("duplicate checkpoint evidence path")
            previous = entry["hash"]
            yield entry
            if checkpoint == through:
                return

    def create(self, scope_id, *, summary, files=(), task_id=None, work_package_id=None,
               pending=(), completed=(), blocked=(), memory_pointers=(), _lifecycle_lock_token=None):
        slug(scope_id)
        state = _items(task_id, work_package_id, pending, completed, blocked, summary, memory_pointers)
        paths = _sequence(files, evidence_path)
        if len({path.casefold() for path in paths}) != len(paths):
            raise ValueError("duplicate checkpoint evidence path")
        folder = f"{BASE}/{scope_id}"
        self.authorize(f"{self.prefix}/{folder}")
        lifecycle_lock = f"{self.prefix}/{LIFECYCLE_LOCK}"
        if _lifecycle_lock_token is not None:
            root_resolved = self.factory.root.resolve(strict=True)
            if (
                not isinstance(_lifecycle_lock_token, WorkspaceLockToken)
                or _lifecycle_lock_token._seal is not _LOCK_SEAL
                or not _lifecycle_lock_token.active
                or _lifecycle_lock_token.shared
                or _lifecycle_lock_token.owner_pid != os.getpid()
                or os.path.normcase(str(_lifecycle_lock_token.root)) != os.path.normcase(str(root_resolved))
                or os.path.normcase(_lifecycle_lock_token.rel) != os.path.normcase(lifecycle_lock)
            ):
                raise ValueError("active lifecycle lock token required")
            lifecycle_ctx = nullcontext()
        else:
            lifecycle_ctx = workspace_lock(self.factory.root, lifecycle_lock, self.authorize)
        with lifecycle_ctx, \
                workspace_lock(self.factory.root, f"{self.prefix}/{LOCK}", self.authorize) as checkpoint_lock_token:
            # Hold the lifecycle lock across ACTIVE validation and checkpoint publication.
            self.factory.ensure_active(self.project_id)
            previous = None
            count = 0
            for count, entry in enumerate(self._chain(scope_id), 1):
                previous = entry["hash"]
            checkpoint_id = f"{count + 1:08d}-{uuid4().hex}"
            rel = f"{self.prefix}/{folder}/{checkpoint_id}.json"
            self.authorize(rel)
            self.authorize(rel + ".tmp")
            evidence = []
            for path in paths:
                self.authorize_read(f"{self.prefix}/{path}")
                evidence.append(asdict(FileEvidence(path, file_hash(self._path(path)))))
            payload = {
                "schema_version": 1, "project_id": self.project_id, "scope_id": scope_id,
                "checkpoint_id": checkpoint_id, "timestamp": datetime.now(timezone.utc).isoformat(),
                **state, "files": evidence, "previous_hash": previous,
            }
            record = {**payload, "hash": record_hash(payload)}
            self._path(folder).mkdir(exist_ok=True)
            for stale_tmp in sorted(self._path(folder).glob("*.json.tmp")):
                stem = stale_tmp.name.removesuffix(".json.tmp")
                if not CHECKPOINT_ID.fullmatch(stem):
                    continue
                self.authorize(f"{self.prefix}/{folder}/{stale_tmp.name}")
                st_info = stale_tmp.lstat()
                if (not stat.S_ISREG(st_info.st_mode)
                        or getattr(st_info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        or not _safe_link_count(stale_tmp, st_info)):
                    raise ValueError(f"unsafe orphaned checkpoint temporary: {stale_tmp.name}")
                stale_tmp.unlink()
            write_data(self.factory.root, rel, record, self.authorize,
                       lock_token=checkpoint_lock_token, new=True)
        return record

    def resume(self, scope_id, checkpoint_id):
        slug(scope_id)
        if not isinstance(checkpoint_id, str) or not CHECKPOINT_ID.fullmatch(checkpoint_id):
            raise ValueError("invalid checkpoint ID")
        for entry in self._chain(scope_id, through=checkpoint_id):
            if entry["checkpoint_id"] == checkpoint_id:
                for data in entry["files"]:
                    evidence = FileEvidence.from_dict(data)
                    self.authorize_read(f"{self.prefix}/{evidence.path}")
                    if file_hash(self._path(evidence.path)) != evidence.sha256:
                        raise ValueError("checkpoint evidence has drifted")
                return entry
        raise ValueError("checkpoint not found in this project and scope")

