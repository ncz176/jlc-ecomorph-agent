"""Atomic `.eprj3` project directory snapshot and SHA-256 verified rollback guard."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any
import uuid

_IGNORED_NAMES = {".git", ".ecomorph_tx", "__pycache__"}


@dataclass
class SnapshotManifest:
    """Pre-mutation snapshot metadata and file-level SHA-256 inventory."""

    project_dir: str
    snapshot_dir: str
    created_at: str
    file_hashes: dict[str, str]
    total_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TransactionDiff:
    """Relative path diff between pre-mutation snapshot and current workspace."""

    added: list[str]
    modified: list[str]
    deleted: list[str]
    unchanged_count: int

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.modified or self.deleted)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["is_empty"] = self.is_empty
        return data


@dataclass
class TransactionResult:
    """Final outcome of a TransactionGuard commit or rollback."""

    ok: bool
    project_dir: str
    snapshot_dir: str
    rolled_back: bool
    verified_restore: bool
    diff: TransactionDiff
    pre_hashes: dict[str, str]
    post_hashes: dict[str, str]
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["diff"] = self.diff.to_dict()
        return data


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _scan_project(project_dir: Path) -> tuple[dict[str, str], int]:
    hashes: dict[str, str] = {}
    total_bytes = 0
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORED_NAMES)
        for fname in sorted(files):
            if fname in _IGNORED_NAMES:
                continue
            fpath = Path(root) / fname
            rel = fpath.relative_to(project_dir).as_posix()
            hashes[rel] = _sha256_file(fpath)
            total_bytes += fpath.stat().st_size
    return hashes, total_bytes


def _ignore_copy(_src: str, names: list[str]) -> set[str]:
    return {name for name in names if name in _IGNORED_NAMES}


class TransactionGuard:
    """Wrap `.eprj3` directory mutations with SHA-256 snapshot and deterministic rollback."""

    def __init__(
        self,
        project_dir: str | Path,
        backup_root: str | Path | None = None,
    ) -> None:
        self.project_dir = Path(project_dir).resolve()
        self._owns_backup_root = backup_root is None
        self._backup_root = (
            Path(tempfile.mkdtemp(prefix="ecomorph_tx_"))
            if backup_root is None
            else Path(backup_root).resolve()
        )
        self._manifest: SnapshotManifest | None = None
        self._closed = False
        self.failed = False
        self.failure_reason: str | None = None

    def mark_failed(self, reason: str) -> None:
        """Mark the active transaction as failed so context exit triggers rollback."""
        self.failed = True
        self.failure_reason = reason

    def begin(self) -> SnapshotManifest:
        """Capture SHA-256 manifest and copy project directory to an atomic snapshot."""
        if self._manifest is not None:
            raise RuntimeError("Transaction has already begun.")
        if not self.project_dir.is_dir():
            raise FileNotFoundError(f"Project directory does not exist: {self.project_dir}")

        self._backup_root.mkdir(parents=True, exist_ok=True)
        tx_id = f"snap_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:8]}"
        snap_dir = self._backup_root / tx_id
        shutil.copytree(self.project_dir, snap_dir, ignore=_ignore_copy)
        hashes, total_bytes = _scan_project(self.project_dir)

        self._manifest = SnapshotManifest(
            project_dir=self.project_dir.as_posix(),
            snapshot_dir=snap_dir.as_posix(),
            created_at=datetime.now(timezone.utc).isoformat(),
            file_hashes=hashes,
            total_bytes=total_bytes,
        )
        return self._manifest

    def diff(self) -> TransactionDiff:
        """Compare current project directory hashes against the pre-mutation snapshot."""
        if self._manifest is None:
            raise RuntimeError("Transaction has not begun yet.")
        pre = self._manifest.file_hashes
        cur, _ = _scan_project(self.project_dir)
        pre_keys = set(pre.keys())
        cur_keys = set(cur.keys())

        added = sorted(cur_keys - pre_keys)
        deleted = sorted(pre_keys - cur_keys)
        modified = sorted(k for k in (pre_keys & cur_keys) if cur[k] != pre[k])
        unchanged = len((pre_keys & cur_keys)) - len(modified)
        return TransactionDiff(
            added=added,
            modified=modified,
            deleted=deleted,
            unchanged_count=unchanged,
        )

    def rollback(self, cleanup_backup: bool = True) -> TransactionResult:
        """Restore the project directory byte-for-byte from snapshot via staging and verify SHA-256.

        On verification failure, the backup snapshot is always preserved to avoid destroying
        the last known-good copy.
        """
        if self._manifest is None:
            raise RuntimeError("Transaction has not begun yet.")
        if self._closed:
            raise RuntimeError("Transaction is already finalized.")

        snap_dir = Path(self._manifest.snapshot_dir)
        diff_before_restore = self.diff()

        uid = uuid.uuid4().hex[:8]
        stage_dir = self.project_dir.parent / f".ecomorph_restore_{uid}"
        old_dir = self.project_dir.parent / f".ecomorph_old_{uid}"

        # Step 1: Materialize snapshot into staging directory before touching live project_dir
        shutil.copytree(snap_dir, stage_dir)

        try:
            old_dir.mkdir(parents=True, exist_ok=True)
            for entry in list(self.project_dir.iterdir()):
                if entry.name in _IGNORED_NAMES:
                    continue
                shutil.move(str(entry), str(old_dir / entry.name))

            for item in list(stage_dir.iterdir()):
                shutil.move(str(item), str(self.project_dir / item.name))
        except Exception as exc:
            # Best-effort restore from old_dir if move failed mid-way
            if old_dir.exists():
                for entry in list(self.project_dir.iterdir()):
                    if entry.name not in _IGNORED_NAMES:
                        shutil.rmtree(entry, ignore_errors=True) if entry.is_dir() else entry.unlink(missing_ok=True)
                for item in list(old_dir.iterdir()):
                    shutil.move(str(item), str(self.project_dir / item.name))
                shutil.rmtree(old_dir, ignore_errors=True)
            shutil.rmtree(stage_dir, ignore_errors=True)
            raise exc

        shutil.rmtree(stage_dir, ignore_errors=True)
        post_hashes, _ = _scan_project(self.project_dir)
        verified = post_hashes == self._manifest.file_hashes
        self._closed = True

        if verified:
            shutil.rmtree(old_dir, ignore_errors=True)
            if cleanup_backup:
                self._cleanup_snapshot_dir()

        return TransactionResult(
            ok=verified,
            project_dir=self.project_dir.as_posix(),
            snapshot_dir=self._manifest.snapshot_dir,
            rolled_back=True,
            verified_restore=verified,
            diff=diff_before_restore,
            pre_hashes=dict(self._manifest.file_hashes),
            post_hashes=post_hashes,
            error=self.failure_reason if verified else "Post-rollback SHA-256 verification mismatch (snapshot preserved).",
        )

    def commit(self, cleanup_backup: bool = True) -> TransactionResult:
        """Finalize a successful mutation and return the computed diff."""
        if self._manifest is None:
            raise RuntimeError("Transaction has not begun yet.")
        if self._closed:
            raise RuntimeError("Transaction is already finalized.")

        tx_diff = self.diff()
        post_hashes, _ = _scan_project(self.project_dir)
        self._closed = True
        if cleanup_backup:
            self._cleanup_snapshot_dir()

        return TransactionResult(
            ok=True,
            project_dir=self.project_dir.as_posix(),
            snapshot_dir=self._manifest.snapshot_dir,
            rolled_back=False,
            verified_restore=True,
            diff=tx_diff,
            pre_hashes=dict(self._manifest.file_hashes),
            post_hashes=post_hashes,
        )

    def _cleanup_snapshot_dir(self) -> None:
        if self._owns_backup_root and self._backup_root.exists():
            shutil.rmtree(self._backup_root, ignore_errors=True)
        elif self._manifest is not None:
            snap = Path(self._manifest.snapshot_dir)
            if snap.exists():
                shutil.rmtree(snap, ignore_errors=True)

    def __enter__(self) -> TransactionGuard:
        self.begin()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, _exc_tb: Any) -> bool:
        if not self._closed:
            if exc_type is not None or self.failed:
                if exc_val is not None and not self.failure_reason:
                    self.failure_reason = str(exc_val)
                self.rollback()
            else:
                self.commit()
        return False
