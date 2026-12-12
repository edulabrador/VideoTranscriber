"""Library regressions, using the actual on-disk exports with no network or models."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from backend.api import app as app_module, routes
from backend.config import settings
from backend.core import edit_transaction, exporter, pipeline
from backend.core.downloader import DownloadResult
from backend.core.edit_transaction import RevisionConflict
from backend.core.history import HistoryItem, HistoryStore
from backend.core.job_manager import JobManager
from backend.core.transcriber import TranscriptionResult, TranscriptSegment


def result(text="Una prueba"):
    return TranscriptionResult(
        [TranscriptSegment(0, 3, text)], "es", 1, 3, text, "small", "cpu", "int8", 1, "balanced",
    )


def save(store, name, text="Una prueba", version=exporter.PROCESSING_VERSION):
    item_id = f"job_{name}"
    source = f"https://youtu.be/{name}"
    exporter.write_all(result(text), store._output_dir / item_id, title=name, source=source,
                       created_at="2026", audio_quality="balanced", processing_version=version)
    store.add_entry(HistoryItem(item_id, "url", source, name, "2026", 3, 2, "es"))
    return store._output_dir / item_id


@pytest.fixture
def store(tmp_path, monkeypatch):
    s = HistoryStore(tmp_path / "history.json", 2, tmp_path / "out")
    for module in (routes, pipeline, app_module):
        monkeypatch.setattr(module, "history_store", s)
    monkeypatch.setattr(routes, "job_manager", JobManager())
    monkeypatch.setattr(settings, "keep_audio", False)
    monkeypatch.setattr(settings, "output_dir", s._output_dir)
    monkeypatch.setattr(settings, "temp_dir", tmp_path / "tmp")
    monkeypatch.setattr(settings, "model_size", "small")
    monkeypatch.setattr(settings, "beam_size", 1)
    monkeypatch.setattr(settings, "device", "cpu")
    return s


@pytest.fixture
def client(store):
    with TestClient(app_module.app, base_url="http://127.0.0.1",
                    client=("127.0.0.1", 50000)) as http:
        yield http


@pytest.mark.parametrize("protected", ["edit", "summary", "none"])
def test_full_library_replacement_is_one_operation(store, client, monkeypatch, protected):
    other = save(store, "first")
    earlier = save(store, "second", version=exporter.PROCESSING_VERSION - 1)
    if protected == "edit":
        store.update_transcript("job_second", {0: "Trabajo revisado"})
    elif protected == "summary":
        (earlier / "summary.md").write_text("Resumen", encoding="utf-8")
    monkeypatch.setattr(routes, "_start_background", routes._run_job)
    monkeypatch.setattr(pipeline.downloader, "download_media", Mock(
        return_value=DownloadResult(Path("unused"), "second", None, 3),
    ))
    monkeypatch.setattr(pipeline, "transcribe_audio", Mock(return_value=result("Nuevo")))
    new = client.post("/api/jobs", json={"url": "https://youtu.be/second", "force": True}).json()
    assert new["status"] == "completed"
    reopened = HistoryStore(store._path, 2, store._output_dir)
    assert other.is_dir() and reopened.load_result("job_first").text == "Una prueba"
    assert reopened.load_result(new["id"]).text == "Nuevo"
    assert earlier.exists() == (protected != "none")
    versions = [item["id"] for item in reopened.list_entries() if item.get("archived")]
    assert versions == ([] if protected == "none" else ["job_second"])
    if protected == "edit":
        assert reopened.load_result("job_second").text == "Trabajo revisado"
    if protected == "summary":
        assert (earlier / "summary.md").read_text(encoding="utf-8") == "Resumen"
    reopened._path.write_text("[", encoding="utf-8")
    recovered = reopened.list_entries()
    assert [item["id"] for item in recovered if item.get("archived")] == versions
    assert reopened.load_result("job_first").text == "Una prueba"
    assert not reopened.orphan_outputs()


def test_duplicate_forced_replacement_only_consumes_one_slot(store):
    save(store, "first")
    save(store, "second")
    for name in ("third", "fourth"):
        folder = store._output_dir / f"job_{name}"
        exporter.write_all(result(), folder, source="second", title=name,
                           created_at="2026", audio_quality="balanced")
        store.add_entry(HistoryItem(folder.name, "url", "https://youtu.be/second", name,
                                    "2026", 3, 2, "es"), replaces="job_second")
    assert [e["id"] for e in store.list_entries()] == ["job_fourth", "job_first"]


def test_first_page_prepares_the_index_for_search_without_reopening_files(store, client, monkeypatch):
    save(store, "a", "Reunión del viernes")
    read = Mock(wraps=store._full_text)
    monkeypatch.setattr(store, "_full_text", read)
    assert client.get("/api/history/page").json()["total"] == 1
    assert read.call_count == 1
    assert client.get("/api/history/page?q=viernes").json()["total"] == 1
    assert read.call_count == 1


@pytest.mark.parametrize("stage", ["json", "midway", "history"])
def test_edit_failure_keeps_every_export_and_the_preview(store, client, monkeypatch, stage):
    folder = save(store, "a")
    before = {f.name: f.read_bytes() for f in folder.iterdir()}
    if stage == "json":
        monkeypatch.setattr(exporter, "write_json", Mock(side_effect=PermissionError()))
    if stage == "history":
        monkeypatch.setattr(store, "_write", Mock(side_effect=OSError()))
    if stage == "midway":
        replace = Path.replace

        def busy(path, target):
            if path.name == "subtitles.vtt" and target == folder / "subtitles.vtt":
                raise PermissionError("busy")
            return replace(path, target)

        monkeypatch.setattr(Path, "replace", busy)
    response = client.patch("/api/jobs/job_a/transcript", json={
        "segments": [{"index": 0, "text": "Otro contenido diferente"}],
    })
    assert response.status_code == 503
    assert {f.name: f.read_bytes() for f in folder.iterdir()} == before
    assert client.get("/api/jobs/job_a/download/txt").content == before["transcript.txt"]
    assert client.get("/api/jobs/job_a/result").json()["text"] == "Una prueba"
    assert store.list_entries()[0]["word_count"] == 2


@pytest.mark.parametrize("committed", [True, False])
def test_interrupted_publication_recovers_on_reopen(store, monkeypatch, committed):
    folder = save(store, "a")
    with monkeypatch.context() as m:
        # Simulate termination just before removing the journal or rolling back.
        m.setattr(edit_transaction, "_finish", Mock(side_effect=SystemExit()))
        if not committed:
            m.setattr(store, "_write", Mock(side_effect=OSError()))
        with pytest.raises(SystemExit):
            store.update_transcript("job_a", {0: "Cambio"})
    reopened = HistoryStore(store._path, 2, store._output_dir)
    wanted = "Cambio" if committed else "Una prueba"
    assert reopened.load_result("job_a").text == wanted
    assert (folder / "transcript.txt").read_text(encoding="utf-8").strip() == wanted
    assert not list(folder.glob(".edit-*")) and not store._journal.exists()


def test_version_and_conflict_protection(store, client):
    folder = save(store, "a", version=1)
    base = client.get("/api/jobs/job_a/result").json()["revision"]
    url = "/api/jobs/job_a/transcript"
    req = {"base_revision": base, "segments": [{"index": 0, "text": "Corregida"}]}
    fresh = client.patch(url, json=req).json()
    assert fresh["revision"] != base
    assert client.patch(url, json=req).status_code == 409
    assert json.loads((folder / "transcript.json").read_text(encoding="utf-8"))["processing_version"] == 1
    assert not store.find_cached("https://youtu.be/a", "balanced", "balanced")


def test_two_simultaneous_editors_cannot_overwrite_each_other(store):
    save(store, "a")
    version = store.load_result("job_a").revision

    def save_change(text):
        try:
            return store.update_transcript("job_a", {0: text}, base_revision=version).text
        except RevisionConflict:
            return None

    with ThreadPoolExecutor(2) as pool:
        edits = list(pool.map(save_change, ["Primera", "Segunda"]))
    assert edits.count(None) == 1 and store.load_result("job_a").text in edits


def test_page_search_is_literal_and_refreshes_after_edits_and_deletion(store, client, monkeypatch):
    save(store, "first", 'Una "cita" con canción')
    save(store, "second", "Una prueba")
    page = "/api/history/page"
    assert client.get(page, params={"limit": 0}).status_code == 422
    assert client.get(page, params={"offset": -1}).status_code == 422
    row = client.get(page, params={"limit": 1, "offset": 1}).json()
    assert row["total"] == 2 and row["items"][0]["id"] == "job_first"
    read = Mock(wraps=store._full_text)
    monkeypatch.setattr(store, "_full_text", read)
    for query in ('"cita"', "ci", "NCIÓ", "Ó", "Una \"cita\" con"):
        assert client.get(page, params={"q": query}).json()["total"] == 1
    assert read.call_count == 2
    other = HistoryStore(store._path, 2, store._output_dir)
    other.update_transcript("job_first", {0: "Otro título"})
    assert not client.get(page, params={"q": "canción"}).json()["items"]
    assert client.get(page, params={"q": "título"}).json()["items"][0]["text"].strip() == "Otro título"
    assert read.call_count == 3
    other.delete_entry("job_first")
    assert client.get(page, params={"q": "título"}).json()["total"] == 0
    assert client.get("/api/history").json()[0]["id"] == "job_second"
