import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from backend.core.fileio import atomic_write_text

from backend.core.transcriber import (
    TranscriptionOptions,
    TranscriptionResult,
    TranscriptSegment,
    TranscriptWord,
)

PROCESSING_VERSION = 3

# A silence longer than this starts a new paragraph in TXT and Markdown.
PARAGRAPH_PAUSE_SECONDS = 1.5
# Common subtitle limits: two lines of up to 42 characters, at most ~6 seconds on screen.
SUBTITLE_LINE_CHARS = 42
SUBTITLE_MAX_LINES = 2
SUBTITLE_CUE_CHARS = SUBTITLE_LINE_CHARS * SUBTITLE_MAX_LINES
SUBTITLE_MAX_SECONDS = 6.0


@dataclass
class Cue:
    start: float
    end: float
    text: str
    speaker: str | None = None


def _timestamp(seconds: float, separator: str) -> str:
    millis = max(0, round(seconds * 1000))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{millis:03d}"


def _srt_timestamp(seconds: float) -> str:
    return _timestamp(seconds, ",")


def _clock(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


@dataclass
class Paragraph:
    start: float
    text: str
    speaker: str | None = None


def paragraphs(segments: list[TranscriptSegment]) -> list[Paragraph]:
    """Group segments into paragraphs, starting a new one after a pause or a speaker change."""
    groups: list[tuple[float, str | None, list[str]]] = []
    previous_end: float | None = None
    for segment in segments:
        if not segment.text:
            continue
        pause = previous_end is not None and segment.start - previous_end > PARAGRAPH_PAUSE_SECONDS
        if not groups or pause or segment.speaker != groups[-1][1]:
            groups.append((segment.start, segment.speaker, []))
        groups[-1][2].append(segment.text)
        previous_end = segment.end
    return [Paragraph(start, " ".join(parts), speaker) for start, speaker, parts in groups]


def _with_speaker(paragraph: Paragraph) -> str:
    return f"{paragraph.speaker}: {paragraph.text}" if paragraph.speaker else paragraph.text


def _timed_words(segment: TranscriptSegment) -> list[TranscriptWord]:
    """Real word timings when available, otherwise times spread by character length."""
    if segment.words:
        return [word for word in segment.words if word.word]
    tokens = segment.text.split()
    if not tokens:
        return []
    duration = max(0.0, segment.end - segment.start)
    total_chars = sum(len(token) + 1 for token in tokens)
    words: list[TranscriptWord] = []
    cursor = segment.start
    for token in tokens:
        span = duration * (len(token) + 1) / total_chars
        words.append(TranscriptWord(start=cursor, end=cursor + span, word=token))
        cursor += span
    return words


def _line_break(text: str) -> int | None:
    """Choose the most balanced space that leaves both lines within the limit."""
    first = len(text) - SUBTITLE_LINE_CHARS - 1
    middle = len(text) // 2
    spaces = (i for i in range(first, SUBTITLE_LINE_CHARS + 1) if text[i] == " ")
    return min(spaces, key=lambda i: abs(i - middle), default=None)


def _wrap(text: str) -> str:
    if len(text) <= SUBTITLE_LINE_CHARS:
        return text
    split = _line_break(text)
    if split is None:  # A single long word or speaker label, with no suitable space.
        return f"{text[:SUBTITLE_LINE_CHARS]}\n{text[SUBTITLE_LINE_CHARS:]}"
    return f"{text[:split]}\n{text[split + 1:]}"


def _cue_words(segment: TranscriptSegment, prefix: str) -> Iterator[TranscriptWord]:
    """Keep normal timings and divide oversized tokens proportionally across cues."""
    for word in _timed_words(segment):
        if not prefix and len(word.word) <= SUBTITLE_CUE_CHARS:
            yield word
            continue
        text = prefix + word.word
        prefix = ""
        start = word.start
        for offset in range(0, len(text), SUBTITLE_CUE_CHARS):
            part = text[offset:offset + SUBTITLE_CUE_CHARS]
            fraction = (offset + len(part)) / len(text)
            end = word.end if fraction == 1 else word.start + (word.end - word.start) * fraction
            yield TranscriptWord(start, end, part)
            start = end


def subtitle_cues(segments: list[TranscriptSegment], *, speaker_labels: bool = False) -> list[Cue]:
    """Split Whisper segments into readable subtitle cues."""
    cues: list[Cue] = []
    for segment in segments:
        # SRT speaker labels are visible. VTT voice annotations are markup.
        changed = not cues or cues[-1].speaker != segment.speaker
        prefix = f"[{segment.speaker}] " if speaker_labels and segment.speaker and changed else ""
        current: list[TranscriptWord] = []
        for word in _cue_words(segment, prefix):
            candidate = " ".join(w.word for w in [*current, word])
            too_long = len(candidate) > SUBTITLE_CUE_CHARS or (
                len(candidate) > SUBTITLE_LINE_CHARS and _line_break(candidate) is None
            )
            too_slow = bool(current) and word.end - current[0].start > SUBTITLE_MAX_SECONDS
            if current and (too_long or too_slow):
                cues.append(_cue(current, segment.speaker))
                current = []
                candidate = word.word
            current.append(word)
            if word.word.endswith((".", "?", "!", "…")) and len(candidate) > SUBTITLE_LINE_CHARS:
                cues.append(_cue(current, segment.speaker))
                current = []
        if current:
            cues.append(_cue(current, segment.speaker))
    return cues


def _cue(words: list[TranscriptWord], speaker: str | None) -> Cue:
    return Cue(words[0].start, words[-1].end, " ".join(w.word for w in words), speaker)


def write_txt(result: TranscriptionResult, path: Path) -> Path:
    blocks = [_with_speaker(item) for item in paragraphs(result.segments)] or [result.text]
    atomic_write_text(path, "\n\n".join(blocks) + "\n")
    return path


def write_srt(result: TranscriptionResult, path: Path) -> Path:
    lines: list[str] = []
    cues = subtitle_cues(result.segments, speaker_labels=True)
    for i, cue in enumerate(cues, start=1):
        lines.append(str(i))
        lines.append(f"{_timestamp(cue.start, ',')} --> {_timestamp(cue.end, ',')}")
        lines.append(_wrap(_cue_text(cue.text)))
        lines.append("")
    atomic_write_text(path, "\n".join(lines))
    return path


def _vtt_escape(text: str) -> str:
    """WebVTT reads '<' as a tag and '&' as an entity, so both must be escaped."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _cue_text(text: str) -> str:
    """'-->' inside a cue would be read as a new timing line."""
    return text.replace("-->", "->")


def write_vtt(result: TranscriptionResult, path: Path) -> Path:
    lines = ["WEBVTT", ""]
    for cue in subtitle_cues(result.segments):
        lines.append(f"{_timestamp(cue.start, '.')} --> {_timestamp(cue.end, '.')}")
        text = _vtt_escape(_wrap(_cue_text(cue.text)))
        # WebVTT voice spans let players style or announce each speaker.
        lines.append(f"<v {_vtt_escape(cue.speaker)}>{text}" if cue.speaker else text)
        lines.append("")
    atomic_write_text(path, "\n".join(lines))
    return path


def write_markdown(result: TranscriptionResult, path: Path, *, title: str, source: str) -> Path:
    lines = [f"# {title}", "", f"Fuente: {source}", ""]
    for paragraph in paragraphs(result.segments) or [Paragraph(0.0, result.text)]:
        speaker = f" **{paragraph.speaker}:**" if paragraph.speaker else ""
        lines.append(f"**[{_clock(paragraph.start)}]**{speaker} {paragraph.text}")
        lines.append("")
    atomic_write_text(path, "\n".join(lines))
    return path


def write_all(
    result: TranscriptionResult,
    output_dir: Path,
    *,
    source: str,
    title: str,
    created_at: str,
    audio_quality: str,
    processing_version: int = PROCESSING_VERSION,
) -> None:
    write_txt(result, output_dir / "transcript.txt")
    write_srt(result, output_dir / "subtitles.srt")
    write_vtt(result, output_dir / "subtitles.vtt")
    write_markdown(result, output_dir / "transcript.md", title=title, source=source)
    write_json(
        result,
        output_dir / "transcript.json",
        source=source,
        title=title,
        created_at=created_at,
        audio_quality=audio_quality,
        processing_version=processing_version,
    )


def write_json(
    result: TranscriptionResult,
    path: Path,
    *,
    source: str,
    title: str,
    created_at: str,
    audio_quality: str = "best",
    processing_version: int = PROCESSING_VERSION,
) -> Path:
    payload = {
        "source": source,
        "title": title,
        "created_at": created_at,
        "language": result.language,
        "language_probability": result.language_probability,
        "duration": result.duration,
        "word_count": result.word_count,
        "model_size": result.model_size,
        "device": result.device,
        "compute_type": result.compute_type,
        "batch_size": result.batch_size,
        "profile": result.profile,
        "processing_version": processing_version,
        "beam_size": result.beam_size,
        "audio_language": result.audio_language,
        "audio_format_id": result.audio_format_id,
        "audio_selection": result.audio_selection,
        "audio_quality": audio_quality,
        "timings": result.timings,
        **result.options.cache_fields(),
        "edited": result.edited,
        "text": result.text,
        "segments": [asdict(seg) for seg in result.segments],
    }
    atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False))
    return path


def read_json(path: Path) -> TranscriptionResult:
    return result_from_payload(json.loads(path.read_text(encoding="utf-8")))


def result_from_payload(payload: dict) -> TranscriptionResult:
    return TranscriptionResult(
        segments=[
            TranscriptSegment(
                start=segment["start"],
                end=segment["end"],
                text=segment["text"],
                words=[
                    TranscriptWord(start=word["start"], end=word["end"], word=word["word"])
                    for word in segment.get("words", [])
                ],
                speaker=segment.get("speaker"),
            )
            for segment in payload["segments"]
        ],
        language=payload["language"],
        language_probability=payload["language_probability"],
        duration=payload["duration"],
        text=payload["text"],
        model_size=payload["model_size"],
        device=payload["device"],
        compute_type=payload.get("compute_type", "unknown"),
        batch_size=payload.get("batch_size", 1),
        profile=payload.get("profile", "balanced"),
        beam_size=payload.get("beam_size", 1),
        audio_language=payload.get("audio_language"),
        audio_format_id=payload.get("audio_format_id"),
        audio_selection=payload.get("audio_selection"),
        timings=payload.get("timings", {}),
        source=payload.get("source", ""),
        edited=payload.get("edited", False),
        options=TranscriptionOptions(
            language=payload.get("requested_language"),
            task=payload.get("task", "transcribe"),
            initial_prompt=payload.get("initial_prompt"),
            word_timestamps=payload.get("word_timestamps", False),
            diarize=payload.get("diarize", False),
            num_speakers=payload.get("num_speakers"),
        ),
    )
