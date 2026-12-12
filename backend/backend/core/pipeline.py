import shutil
import threading
import time
import logging
from collections import deque
from math import ceil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from backend.config import settings
from backend.core import diarizer, downloader, validators
from backend.core.audio import make_listening_copy, normalize_to_wav16k_mono
from backend.core.downloader import AudioQuality
from backend.core.errors import AudioExtractionError, JobCancelledError, TranscriberError
from backend.core.exporter import write_all
from backend.core.history import HistoryItem, history_store
from backend.core.job_manager import JobStatus
from backend.core.job_temp import JobTemp
from backend.core.model_manager import model_cache
from backend.core.transcriber import (
    TranscriptionOptions,
    TranscriptionProfile,
    TranscriptionResult,
    transcribe_audio,
)

StageCallback = Callable[[JobStatus, str, int | None], None]
LISTENING_COPY = "audio.m4a"
logger = logging.getLogger(__name__)


class TranscriptionTurns:
    """First-come, first-served access to the single transcription slot."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._waiting: deque[object] = deque()
        self._running = False

    def acquire(
        self, cancel_event: threading.Event, on_position: Callable[[int], None],
    ) -> None:
        ticket = object()
        with self._condition:
            self._waiting.append(ticket)
        last_position = None
        try:
            while True:
                with self._condition:
                    if cancel_event.is_set():
                        raise JobCancelledError()
                    if self._waiting[0] is ticket and not self._running:
                        self._waiting.popleft()
                        self._running = True
                        return
                    # Jobs ahead of this one, counting the one being transcribed.
                    position = self._waiting.index(ticket) + int(self._running)
                if position != last_position:
                    on_position(position)
                    last_position = position
                with self._condition:
                    self._condition.wait(0.25)
        except BaseException:
            with self._condition:
                if ticket in self._waiting:
                    self._waiting.remove(ticket)
                self._condition.notify_all()
            raise

    def try_acquire_idle(self) -> bool:
        with self._condition:
            if self._running or self._waiting:
                return False
            self._running = True
            return True

    def release(self) -> None:
        with self._condition:
            self._running = False
            self._condition.notify_all()


_TURNS = TranscriptionTurns()
_DIARIZATION_TURNS = TranscriptionTurns()


class PreparationSlots:
    """Bounds how many jobs download or convert audio at the same time.

    Without it, queuing many links starts every download at once: they compete for
    bandwidth and fill the temporary folder with audio that waits hours for its turn.
    """

    def __init__(self, limit: int) -> None:
        self._limit = max(1, limit)
        self._condition = threading.Condition()
        self._active = 0

    def acquire(self, cancel_event: threading.Event, on_wait: Callable[[], None]) -> None:
        waited = False
        with self._condition:
            while True:
                if cancel_event.is_set():
                    raise JobCancelledError()
                if self._active < self._limit:
                    self._active += 1
                    return
                if not waited:
                    on_wait()
                    waited = True
                self._condition.wait(0.25)

    def release(self) -> None:
        with self._condition:
            self._active -= 1
            self._condition.notify_all()


_PREPARATION = PreparationSlots(settings.max_concurrent_downloads)


def release_idle_models() -> bool:
    """Free cached models after the configured idle time. True when memory was freed."""
    idle_limit = settings.model_idle_unload_seconds
    if not idle_limit or model_cache.idle_seconds() < idle_limit:
        return False
    if not _TURNS.try_acquire_idle():
        return False
    try:
        freed = model_cache.clear()
    finally:
        _TURNS.release()
    if freed:
        logger.info("Modelos liberados tras %.0f s sin uso", idle_limit)
    return freed


@dataclass
class URLSource:
    url: str


@dataclass
class FileSource:
    path: Path
    original_name: str
    upload: JobTemp | None = None


Source = URLSource | FileSource


def _noop_stage(_status: JobStatus, _message: str, _progress: int | None = None) -> None:
    pass


def _identify_speakers(
    result: TranscriptionResult,
    audio_path: Path,
    options: TranscriptionOptions,
    cancel_event: threading.Event,
    on_stage: StageCallback,
    start_percent: int,
) -> None:
    started = time.perf_counter()
    on_stage(
        "diarizing",
        "Identificando hablantes..."
        if diarizer.models_ready()
        else "Descargando el modelo de hablantes (unos 33 MB, solo la primera vez)...",
        start_percent,
    )

    def report(percent: int) -> None:
        overall = start_percent + round(percent * (98 - start_percent) / 100)
        on_stage("diarizing", f"Identificando hablantes: {percent} %.", overall)

    turns = diarizer.diarize(audio_path, options.num_speakers, cancel_event, report)
    result.segments = diarizer.assign_speakers(result.segments, turns)
    result.timings["diarization"] = time.perf_counter() - started


def run_pipeline(
    job_id: str,
    source: Source,
    *,
    cancel_event: threading.Event | None = None,
    on_stage: StageCallback = _noop_stage,
    output_dir: Path | None = None,
    profile: TranscriptionProfile = "balanced",
    audio_quality: AudioQuality = "balanced",
    options: TranscriptionOptions | None = None,
    record_history: bool = True,
    replaces: str | None = None,
    on_retired: Callable[[str], None] | None = None,
) -> TranscriptionResult:
    options = options or TranscriptionOptions()
    cancel_event = cancel_event or threading.Event()
    output_dir = output_dir or (settings.output_dir / job_id)
    upload = source.upload if isinstance(source, FileSource) else None
    workspace = upload or JobTemp(settings.temp_dir / job_id)
    job_temp_dir = workspace.path
    # A failed or cancelled job must not leave a half-written folder (for example
    # the audio copy) that no history entry points to.
    output_is_new = not output_dir.exists()
    succeeded = False
    started_at = time.perf_counter()
    timings: dict[str, float] = {}

    try:
        if cancel_event.is_set():
            raise JobCancelledError()
        if upload is None:
            workspace.create()
        if isinstance(source, URLSource):
            validators.validate_supported_url(source.url)

            _PREPARATION.acquire(cancel_event, lambda: on_stage(
                "queued", "En cola: esperando a que terminen otras descargas...", 0,
            ))
            try:
                download_started = time.perf_counter()
                on_stage("downloading", "Consultando el vídeo y las pistas de audio...", 1)

                def report_download(message: str, percent: int | None) -> None:
                    overall = 1 if percent is None else 1 + round(percent * 0.19)
                    on_stage("downloading", message, overall)

                download_result = downloader.download_media(
                    source.url,
                    job_temp_dir,
                    settings.cookies_file,
                    cancel_event,
                    on_progress=report_download,
                    cobalt_api_url=settings.cobalt_api_url,
                    audio_quality=audio_quality,
                )
                timings["download"] = time.perf_counter() - download_started
            finally:
                _PREPARATION.release()
            raw_audio_path = download_result.audio_path
            title = download_result.title
            source_label = source.url
            source_type = "url"
            transcription_start = 20
            audio_label = (
                f"Audio: {download_result.audio_language} (original)"
                if download_result.audio_selection == "original"
                else "Audio: pista por defecto, no identificada"
            )
        else:
            _PREPARATION.acquire(cancel_event, lambda: on_stage(
                "queued", "En cola: esperando a que terminen otras preparaciones de audio...", 0,
            ))
            try:
                preparation_started = time.perf_counter()
                on_stage("extracting_audio", "Preparando el audio del archivo subido...", 0)
                raw_audio_path = normalize_to_wav16k_mono(
                    source.path, job_temp_dir / "audio.wav", cancel_event,
                    timeout=settings.audio_preparation_timeout_seconds,
                )
                timings["audio_preparation"] = time.perf_counter() - preparation_started
            finally:
                _PREPARATION.release()
            title = source.original_name
            source_label = source.original_name
            source_type = "file"
            transcription_start = 0
            audio_label = "Audio: archivo subido"

        queue_started = time.perf_counter()
        on_stage("queued", f"En cola. Esperando turno de procesamiento. {audio_label}", transcription_start)

        def report_position(ahead: int) -> None:
            if ahead:
                waiting = "1 trabajo" if ahead == 1 else f"{ahead} trabajos"
                on_stage("queued", f"En cola: {waiting} por delante. {audio_label}", transcription_start)

        _TURNS.acquire(cancel_event, report_position)

        # Identifying speakers takes the last stretch of the bar when it was requested.
        transcription_end = 88 if options.diarize else 98

        def report_transcription(percent: int, eta_seconds: int | None) -> None:
            overall = transcription_start + round(
                percent * (transcription_end - transcription_start) / 100
            )
            if eta_seconds is None:
                remaining = "Calculando el tiempo restante."
            elif eta_seconds < 60:
                remaining = "Queda menos de 1 minuto."
            else:
                remaining = f"Quedan aproximadamente {ceil(eta_seconds / 60)} minutos."
            on_stage(
                "transcribing",
                f"Transcribiendo audio: {percent} %. {remaining} {audio_label}",
                overall,
            )

        diarize = bool(options.diarize)
        try:
            timings["queue"] = time.perf_counter() - queue_started
            if cancel_event.is_set():
                raise JobCancelledError()
            result = transcribe_audio(
                raw_audio_path,
                settings.model_size,
                settings.device,
                settings.compute_type,
                cancel_event,
                settings.batch_size,
                settings.beam_size,
                profile,
                report_transcription,
                lambda status, message: on_stage(
                    status, f"{message} {audio_label}", transcription_start
                ),
                options=options,
            )
            if isinstance(source, URLSource):
                result.audio_language = download_result.audio_language
                result.audio_format_id = download_result.audio_format_id
                result.audio_selection = download_result.audio_selection
            diarize = diarize and bool(result.segments)
            if diarize and result.device != "cuda":
                # On the CPU, speaker identification keeps the slot it already holds:
                # releasing it would send this job to the back of the queue.
                _identify_speakers(result, raw_audio_path, options, cancel_event,
                                   on_stage, transcription_end)
                diarize = False
        finally:
            model_cache.touch()
            _TURNS.release()

        if diarize:
            # After a GPU transcription, speakers are identified on the CPU in a separate
            # turn, leaving the GPU free for the next job.
            def report_diarization_position(ahead: int) -> None:
                if ahead:
                    on_stage(
                        "diarizing",
                        "Transcripción lista. Esperando para identificar hablantes...",
                        transcription_end,
                    )

            _DIARIZATION_TURNS.acquire(cancel_event, report_diarization_position)
            try:
                _identify_speakers(result, raw_audio_path, options, cancel_event,
                                   on_stage, transcription_end)
            finally:
                _DIARIZATION_TURNS.release()

        if settings.keep_audio:
            on_stage("exporting", "Guardando el audio para poder escucharlo...", 99)
            copy_started = time.perf_counter()
            try:
                make_listening_copy(
                    raw_audio_path, output_dir / LISTENING_COPY, cancel_event,
                    timeout=settings.audio_preparation_timeout_seconds,
                )
                result.timings["audio_copy"] = time.perf_counter() - copy_started
            except AudioExtractionError as exc:
                # Playback is a convenience; the transcript is still complete without it.
                logger.warning("No se pudo guardar el audio de %s: %s", job_id, exc.message)

        on_stage("exporting", "Preparando los archivos...", 99)
        result.timings.update(timings)
        result.source = source_label
        created_at = datetime.now(timezone.utc).isoformat()
        result.timings["processing_total"] = time.perf_counter() - started_at
        write_all(
            result,
            output_dir,
            source=source_label,
            title=title,
            created_at=created_at,
            audio_quality=audio_quality,
        )

        if record_history:
            retired = history_store.add_entry(
                HistoryItem(
                    id=job_id,
                    source_type=source_type,
                    source=source_label,
                    title=title,
                    created_at=created_at,
                    duration=result.duration,
                    word_count=result.word_count,
                    language=result.language,
                ),
                replaces=replaces,
            )
            if on_retired:
                for removed_id in retired:
                    on_retired(removed_id)
        logger.info("Job %s timings (seconds): %s", job_id, result.timings)

        succeeded = True
        on_stage("completed", "Transcripción completada.", 100)
        return result
    except TranscriberError:
        raise
    except Exception as exc:  # noqa: BLE001 - single boundary that wraps any unexpected failure
        raise TranscriberError(f"Se produjo un error inesperado: {exc}") from exc
    finally:
        workspace.cleanup()
        if not succeeded and output_is_new:
            shutil.rmtree(output_dir, ignore_errors=True)
