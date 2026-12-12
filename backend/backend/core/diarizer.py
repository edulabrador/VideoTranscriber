"""Speaker diarization with sherpa-onnx: pyannote segmentation + WeSpeaker embeddings.

Runs on ONNX Runtime, so it needs neither PyTorch nor a Hugging Face token. The two
models (about 33 MB) are downloaded from the sherpa-onnx releases on first use and
checked against pinned SHA-256 hashes.
"""
import hashlib
import logging
import os
import shutil
import tarfile
import tempfile
import threading
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.request import urlopen

from backend.config import settings
from backend.core.errors import DiarizationError, JobCancelledError
from backend.core.transcriber import TranscriptSegment, TranscriptWord

logger = logging.getLogger(__name__)
SAMPLE_RATE = 16000
_RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"


@dataclass(frozen=True)
class _ModelFile:
    name: str
    url: str
    sha256: str
    member: str | None = None  # File to extract when the download is a tar archive.


SEGMENTATION_MODEL = _ModelFile(
    "segmentation.onnx",
    f"{_RELEASES}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
    "24615ee884c897d9d2ba09bb4d30da6bb1b15e685065962db5b02e76e4996488",
    "sherpa-onnx-pyannote-segmentation-3-0/model.onnx",
)
EMBEDDING_MODEL = _ModelFile(
    "embedding.onnx",
    f"{_RELEASES}/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx",
    # Upstream replaced this asset on 2026-12-07 (release asset 845903141).
    "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b",
)


@dataclass
class SpeakerTurn:
    start: float
    end: float
    speaker: int


class _Cancelled(Exception):
    """Raised from the progress callback; sherpa-onnx stops and re-raises it."""


def _models_dir() -> Path:
    return settings.models_dir / "diarization"


def models_ready() -> bool:
    return all((_models_dir() / spec.name).is_file() for spec in (SEGMENTATION_MODEL, EMBEDDING_MODEL))


def _download(spec: _ModelFile, target_dir: Path, cancel_event: threading.Event) -> None:
    target = target_dir / spec.name
    if target.is_file():
        return
    target_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target_dir) as scratch:
        download = Path(scratch) / "download"
        digest = hashlib.sha256()
        try:
            with urlopen(spec.url, timeout=60) as response, download.open("wb") as output:
                while chunk := response.read(1024 * 1024):
                    if cancel_event.is_set():
                        raise JobCancelledError()
                    digest.update(chunk)
                    output.write(chunk)
        except OSError as exc:
            raise DiarizationError(
                f"No se pudo descargar el modelo de identificación de hablantes: {exc}"
            ) from exc
        if digest.hexdigest() != spec.sha256:
            raise DiarizationError("El modelo de hablantes descargado no supera la verificación")
        source = download
        if spec.member:
            with tarfile.open(download, "r:bz2") as archive:
                member = archive.getmember(spec.member)
                extracted = archive.extractfile(member)
                if extracted is None:
                    raise DiarizationError("El archivo del modelo de hablantes está incompleto")
                source = Path(scratch) / "model.onnx"
                with extracted, source.open("wb") as output:
                    shutil.copyfileobj(extracted, output)
        os.replace(source, target)


def ensure_models(cancel_event: threading.Event) -> tuple[Path, Path]:
    directory = _models_dir()
    for spec in (SEGMENTATION_MODEL, EMBEDDING_MODEL):
        _download(spec, directory, cancel_event)
    return directory / SEGMENTATION_MODEL.name, directory / EMBEDDING_MODEL.name


def diarize(
    audio_path: Path,
    num_speakers: int | None,
    cancel_event: threading.Event,
    on_progress: Callable[[int], None] | None = None,
) -> list[SpeakerTurn]:
    """Who speaks when. ``num_speakers`` of None estimates the count from the audio."""
    import sherpa_onnx
    from faster_whisper import decode_audio

    if cancel_event.is_set():
        raise JobCancelledError()
    segmentation, embedding = ensure_models(cancel_event)
    threads = max(1, min(8, os.cpu_count() or 1))
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(segmentation)
            ),
            num_threads=threads,
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(embedding), num_threads=threads,
        ),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=num_speakers or -1,
            threshold=settings.diarization_threshold,
        ),
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not config.validate():
        raise DiarizationError("La configuración de identificación de hablantes no es válida")

    try:
        audio = decode_audio(str(audio_path), sampling_rate=SAMPLE_RATE)
        engine = sherpa_onnx.OfflineSpeakerDiarization(config)

        def progress(done: int, total: int) -> int:
            if cancel_event.is_set():
                raise _Cancelled()
            if on_progress and total:
                on_progress(min(100, round(done * 100 / total)))
            return 0

        result = engine.process(audio, callback=progress).sort_by_start_time()
    except _Cancelled as exc:
        raise JobCancelledError() from exc
    except DiarizationError:
        raise
    except Exception as exc:  # noqa: BLE001 - surface native failures as a typed error
        raise DiarizationError(f"No se pudo identificar a los hablantes: {exc}") from exc
    return [SpeakerTurn(float(turn.start), float(turn.end), int(turn.speaker)) for turn in result]


class _SpeakerIndex:
    """Find overlapping turns without scanning the entire recording for every word."""

    def __init__(self, turns: list[SpeakerTurn]) -> None:
        self.turns = sorted(turns, key=lambda turn: turn.start)
        self.starts = [turn.start for turn in self.turns]
        # Ends need not be sorted when voices overlap. Keep the latest end so far
        # and its speaker for the nearest-neighbour fallback in silent gaps.
        self.ends: list[float] = []
        self.previous: list[int] = []
        latest = self.turns[0]
        for turn in self.turns:
            if turn.end > latest.end:
                latest = turn
            self.ends.append(latest.end)
            self.previous.append(latest.speaker)

    def speaker_at(self, start: float, end: float) -> int:
        first = bisect_right(self.ends, start)
        stop = bisect_left(self.starts, end)
        totals: dict[int, float] = {}
        covered: dict[int, float] = {}
        for index in range(first, stop):
            turn = self.turns[index]
            # Count the union of each speaker's intervals, even for nested turns.
            left = max(turn.start, covered.get(turn.speaker, start))
            right = min(end, turn.end)
            if right > left:
                totals[turn.speaker] = totals.get(turn.speaker, 0.0) + (right - left)
                covered[turn.speaker] = right
        if totals:
            return max(totals, key=totals.__getitem__)
        middle = (start + end) / 2
        if first and (
            first == len(self.turns)
            or middle - self.ends[first - 1] <= self.starts[first] - middle
        ):
            return self.previous[first - 1]
        return self.turns[first].speaker


def speaker_label(index: int) -> str:
    return f"Hablante {index}"


def assign_speakers(
    segments: list[TranscriptSegment], turns: list[SpeakerTurn],
) -> list[TranscriptSegment]:
    """Label each segment with its speaker, splitting segments at word-level changes.

    Speakers are numbered in order of first appearance: "Hablante 1", "Hablante 2"...
    """
    if not turns:
        return segments
    speakers = _SpeakerIndex(turns)
    pieces: list[tuple[TranscriptSegment, int]] = []
    for segment in segments:
        if not segment.words:
            pieces.append((segment, speakers.speaker_at(segment.start, segment.end)))
            continue
        runs: list[tuple[int, list[TranscriptWord]]] = []
        for word in segment.words:
            speaker = speakers.speaker_at(word.start, word.end)
            if runs and runs[-1][0] == speaker:
                runs[-1][1].append(word)
            else:
                runs.append((speaker, [word]))
        for speaker, words in runs:
            text = " ".join(word.word for word in words) if len(runs) > 1 else segment.text
            pieces.append((
                TranscriptSegment(words[0].start, words[-1].end, text, words)
                if len(runs) > 1 else segment,
                speaker,
            ))

    numbering: dict[int, int] = {}
    labelled: list[TranscriptSegment] = []
    for segment, raw in pieces:
        if raw not in numbering:
            numbering[raw] = len(numbering) + 1
        label = speaker_label(numbering[raw])
        labelled.append(replace(segment, speaker=label))
    return labelled
