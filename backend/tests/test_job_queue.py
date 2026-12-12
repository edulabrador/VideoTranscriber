"""Job lifetimes across startup, the upload handler, and the worker pool."""

import asyncio
import io
import subprocess
import sys
import threading
from unittest.mock import Mock

import pytest
from fastapi import UploadFile
from starlette.datastructures import Headers

from backend.api import app, routes
from backend.config import settings
from backend.core import pipeline
from backend.core.downloader import DownloadResult
from backend.core.errors import JobCancelledError
from backend.core.job_manager import JobManager
from backend.core.job_temp import JobTemp
from backend.core.transcriber import TranscriptionOptions


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "temp_dir", tmp_path / "temp")
    monkeypatch.setattr(settings, "output_dir", tmp_path / "output")
    monkeypatch.setattr(routes, "job_manager", JobManager())
    monkeypatch.setattr(routes, "_JOB_FUTURES", {})
    monkeypatch.setattr(pipeline, "_TURNS", pipeline.TranscriptionTurns())
    monkeypatch.setattr(pipeline, "_PREPARATION", pipeline.PreparationSlots(2))


def test_another_process_cannot_reap_live_media():
    folder = settings.temp_dir / "job_active"
    workspace = JobTemp(folder)
    workspace.create()
    media = folder / "audio.wav"
    media.write_bytes(b"active")
    try:
        subprocess.run(
            [sys.executable, "-c",
             "import sys; from pathlib import Path; from backend.core.job_temp import JobTemp; "
             "assert not JobTemp(Path(sys.argv[1])).remove_if_inactive()", str(folder)],
            check=True, timeout=20,
        )
        assert media.read_bytes() == b"active"
    finally:
        workspace.release()
    assert app.remove_stale_temp_files() == 1
    assert not list(settings.temp_dir.iterdir())


def test_cli_media_stays_protected_until_cancelled(tmp_path, monkeypatch):
    def convert(_source, path, *_args, **_kwargs):
        path.write_bytes(b"audio")
        assert app.remove_stale_temp_files() == 0
        assert path.read_bytes() == b"audio"
        raise JobCancelledError()

    original = tmp_path / "clip.mp4"
    original.write_bytes(b"video")
    monkeypatch.setattr(pipeline, "normalize_to_wav16k_mono", convert)
    with pytest.raises(JobCancelledError):
        pipeline.run_pipeline("job_cli", pipeline.FileSource(original, original.name))
    assert original.read_bytes() == b"video"
    assert not list(settings.temp_dir.iterdir())


def upload():
    file = UploadFile(io.BytesIO(b"audio"), filename="clip.wav",
                      headers=Headers({"content-type": "audio/wav"}))
    return asyncio.run(routes.create_job_from_upload(file))


def test_upload_submission_error_does_not_leave_media(monkeypatch):
    monkeypatch.setattr(routes, "_start_background", Mock(side_effect=RuntimeError("closed")))
    with pytest.raises(RuntimeError, match="closed"):
        upload()
    assert routes.job_manager.list_jobs()[0].status == "failed"
    assert not list(settings.temp_dir.iterdir())


def test_upload_remains_locked_during_handoff_and_worker_releases_it(monkeypatch):
    def convert(source, *_args, **_kwargs):
        assert app.remove_stale_temp_files() == 0
        assert source.read_bytes() == b"audio"
        raise JobCancelledError()

    monkeypatch.setattr(pipeline, "normalize_to_wav16k_mono", convert)
    with routes._job_executor(1) as workers:
        monkeypatch.setattr(routes, "_JOB_EXECUTOR", workers)
        job = upload()
    assert routes.job_manager.get_job(job.id).status == "cancelled"
    assert not list(settings.temp_dir.iterdir())


def test_slow_transcription_bounds_preparation_and_cancels_pending_uploads(monkeypatch):
    ready = threading.Event()
    running = threading.Event()
    release = threading.Event()
    prepared = []

    def download(_url, folder, *_args, **_kwargs):
        path = folder / "audio.wav"
        path.write_bytes(b"prepared")
        prepared.append(path)
        if len(prepared) == 3:
            ready.set()
        return DownloadResult(path, "Synthetic", None, 1)

    def transcribe(*_args, **_kwargs):
        running.set()
        assert release.wait(10)
        raise JobCancelledError()

    monkeypatch.setattr(pipeline.downloader, "download_media", download)
    monkeypatch.setattr(pipeline, "transcribe_audio", transcribe)
    with routes._job_executor(2) as workers:
        monkeypatch.setattr(routes, "_JOB_EXECUTOR", workers)
        try:
            for index in range(10):
                job = routes.job_manager.create_job()
                routes._start_background(
                    job.id, pipeline.URLSource(f"https://youtu.be/clip{index}"),
                    "balanced", "balanced", TranscriptionOptions(),
                )
            assert running.wait(5) and ready.wait(5)
            first = upload()
            second = upload()
            assert app.remove_stale_temp_files() == 0
            assert (settings.temp_dir / first.id / "upload.media").read_bytes() == b"audio"
            assert routes.cancel_job(first.id).status == "cancelled"
            assert not (settings.temp_dir / first.id).exists()
            assert len(prepared) == 3  # Active audio plus two more, not the whole batch.
        finally:
            routes.shutdown()
            release.set()
        assert routes.job_manager.get_job(second.id).status == "cancelled"
    assert not routes._JOB_FUTURES
    assert all(job.status == "cancelled" for job in routes.job_manager.list_jobs())
    assert not list(settings.temp_dir.iterdir())


def test_cancellation_has_priority_over_an_available_slot():
    cancel = threading.Event()
    cancel.set()
    slots = pipeline.PreparationSlots(1)
    turns = pipeline.TranscriptionTurns()
    with pytest.raises(JobCancelledError):
        slots.acquire(cancel, lambda: None)
    with pytest.raises(JobCancelledError):
        turns.acquire(cancel, lambda _ahead: None)
    assert turns.try_acquire_idle()
    turns.release()
