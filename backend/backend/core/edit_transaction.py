"""Publish all five exports together under the existing history lock.

A small intent record survives process interruption. The history write is the
commit point. Backups stay next to their originals, even on a separate volume.
"""
import json
import re
import shutil
import uuid
from collections.abc import Callable
from pathlib import Path

from backend.core.exporter import write_all
from backend.core.fileio import atomic_write_text
from backend.core.transcriber import TranscriptionResult

_EXPORTS = ("transcript.txt", "subtitles.srt", "subtitles.vtt", "transcript.md", "transcript.json")


class RevisionConflict(Exception):
    """The editor was opened on an older version of this transcript."""


def _finish(folder: Path, token: str, journal: Path, committed: bool) -> None:
    staging = folder / f".edit-{token}"
    if not committed:
        for name in _EXPORTS:
            previous = staging / f"old-{name}"
            if previous.exists() and not (staging / name).exists():
                previous.replace(folder / name)
            elif (staging / f"missing-{name}").exists():
                (folder / name).unlink(missing_ok=True)
    journal.unlink(missing_ok=True)
    shutil.rmtree(staging, ignore_errors=True)


def recover_edit(journal: Path, history: Path, job_dir: Callable[[str], Path | None]) -> None:
    if not journal.exists():
        return
    operation = json.loads(journal.read_text(encoding="utf-8"))
    item_id, token = operation["id"], operation["token"]
    folder = job_dir(item_id)
    if folder is None or not re.fullmatch(r"[a-f0-9]{32}", token):
        raise OSError("No se pudo identificar la edición pendiente")
    entries = json.loads(history.read_text(encoding="utf-8"))
    committed = any(e.get("id") == item_id and e.get("edit_id") == token for e in entries)
    _finish(folder, token, journal, committed)


def publish_edit(
    folder: Path, journal: Path, result: TranscriptionResult, payload: dict, entry: dict,
    commit: Callable[[], None],
) -> None:
    token = uuid.uuid4().hex
    staging = folder / f".edit-{token}"
    staging.mkdir()
    try:
        write_all(
            result, staging, source=payload.get("source", entry.get("source", "")),
            title=payload.get("title", entry.get("title", "")),
            created_at=payload.get("created_at", entry.get("created_at", "")),
            audio_quality=payload.get("audio_quality", "best"),
            processing_version=payload.get("processing_version", 0),
        )
        with (staging / "transcript.txt").open(encoding="utf-8") as text:
            entry.update(preview=text.read(240), word_count=result.word_count, edit_id=token)
        atomic_write_text(journal, json.dumps({"id": entry["id"], "token": token}))
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    try:
        for name in _EXPORTS:
            target = folder / name
            if target.exists():
                shutil.copy2(target, staging / f"old-{name}")
            else:
                (staging / f"missing-{name}").touch()
            (staging / name).replace(target)
        commit()
    except BaseException:
        _finish(folder, token, journal, committed=False)
        raise
    # A busy marker can be cleaned on the next access. The edit is already committed.
    try:
        _finish(folder, token, journal, committed=True)
    except OSError:
        pass
