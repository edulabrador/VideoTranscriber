import { useEffect, useState } from "react";

import { del, postJson } from "../api/client";
import { isTerminalStatus } from "../api/types";
import type { HistoryItem, JobResponse } from "../api/types";
import { useJobContext } from "../context/JobContext";
import { useHistory } from "../hooks/useHistory";
import { removeDraft, readDraft } from "../lib/drafts";
import { Icon } from "./Icon";
import { HISTORY_CHANGED_EVENT } from "./JobQueue";

function savedDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Guardado"
    : new Intl.DateTimeFormat("es", { day: "numeric", month: "short" }).format(
        date,
      );
}

export function HistoryList() {
  const [deleteFiles, setDeleteFiles] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { entries, total, query, setQuery, page, pages, setPage, refresh, error, loading } = useHistory();
  const { state, dispatch } = useJobContext();
  const jobActive = Boolean(state.status && !isTerminalStatus(state.status));

  const open = (id: string) => {
    setActionError(null);
    // Let the same cancellable poll as the queue load the result exactly once.
    dispatch({ type: "START_JOB", jobId: id });
    requestAnimationFrame(() =>
      (document.getElementById("transcript") ?? document.getElementById("job-progress"))
        ?.scrollIntoView({ behavior: "smooth", block: "start" }),
    );
  };

  const retry = async (entry: HistoryItem) => {
    setBusy(true);
    setActionError(null);
    try {
      // Repeat the request that failed: same profile, quality and options.
      const job = await postJson<JobResponse>("/api/jobs", {
        ...(entry.retry ?? {}),
        url: entry.source,
        force: true,
      });
      await del(`/api/history/${entry.id}`);
      dispatch({ type: "START_JOB", jobId: job.id });
      refresh();
    } catch (err) {
      setActionError(
        err instanceof Error
          ? err.message
          : "No se pudo reintentar la transcripción",
      );
    } finally {
      setBusy(false);
    }
  };

  const remove = async (entry: HistoryItem) => {
    const draftWarning = readDraft(entry.id) ? " También se descartará el borrador de esta pestaña." : "";
    if (
      !window.confirm(
        `¿Eliminar «${entry.title}» del historial?${deleteFiles ? " También se borrarán sus archivos guardados." : " Se conservarán los archivos guardados."}${draftWarning}`,
      )
    )
      return;
    setBusy(true);
    setActionError(null);
    try {
      await del(`/api/history/${entry.id}?delete_files=${deleteFiles}`);
      removeDraft(entry.id);
      dispatch({ type: "RESET", jobId: entry.id });
      refresh();
    } catch (err) {
      setActionError(
        err instanceof Error
          ? err.message
          : "No se pudo eliminar la transcripción",
      );
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (state.status === "completed" || state.status === "failed") refresh();
  }, [state.status, refresh]);

  useEffect(() => {
    window.addEventListener(HISTORY_CHANGED_EVENT, refresh);
    return () => window.removeEventListener(HISTORY_CHANGED_EVENT, refresh);
  }, [refresh]);

  return (
    <section className="panel library-panel" aria-labelledby="library-title">
      <div className="library-heading">
        <div>
          <Icon name="library" size={19} />
          <h2 id="library-title">Tu biblioteca</h2>
        </div>
        <span
          className="count-badge"
          aria-label={`${total} resultados`}
        >
          {total}
        </span>
      </div>
      <div className="search-field">
        <Icon name="search" size={15} />
        <input
          type="search"
          aria-label="Buscar en el historial"
          placeholder="Busca entre tus ideas..."
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </div>
      <details className="library-options">
        <summary>Opciones del historial</summary>
        <label className="checkbox-label">
          <input
            type="checkbox"
            checked={deleteFiles}
            onChange={(event) => setDeleteFiles(event.target.checked)}
          />
          Al eliminar, borrar también los archivos guardados
        </label>
      </details>
      {(actionError || error) && (
        <div className="message error" role="alert">
          {actionError || error}
          {error && (
            <button type="button" className="text-button" onClick={refresh}>
              Reintentar <Icon name="arrow" size={12} />
            </button>
          )}
        </div>
      )}
      {!entries.length && !error && !loading && (
        <div className="library-empty">
          <div className="empty-library-icon" aria-hidden="true">
            <Icon name={query ? "search" : "file"} size={27} />
          </div>
          <h3>
            {query
              ? "No se encontraron transcripciones."
              : "Tus ideas, en un solo lugar."}
          </h3>
          <p>
            {query
              ? "Prueba con otro título, enlace o palabra del texto."
              : "Todavía no hay transcripciones guardadas. La primera aparecerá aquí."}
          </p>
        </div>
      )}
      {entries.length > 0 && (
        <ul key={`${query}:${page}`} className="library-list" aria-busy={loading}>
          {entries.map((entry) => {
            const failed = entry.status === "failed";
            return (
              <li
                key={entry.id}
                className={`library-item ${failed ? "failed" : ""}`}
              >
                <div className="library-item-head">
                  <span className="library-file-icon">
                    <Icon name={failed ? "close" : "file"} size={17} />
                  </span>
                  <div className="library-item-main">
                    <h3 title={entry.title}>{entry.title}</h3>
                    <p className="library-item-meta">
                      {savedDate(entry.created_at)} ·{" "}
                      {entry.archived && "Versión anterior · "}
                      {failed
                        ? "No se pudo transcribir"
                        : `${entry.word_count} palabras`}
                    </p>
                  </div>
                </div>
                <p className="library-preview">
                  {failed ? entry.error : entry.text || entry.source}
                </p>
                <div className="library-item-actions">
                  {failed ? (
                    entry.source_type === "url" && (
                      <button
                        type="button"
                        disabled={busy || jobActive}
                        onClick={() => retry(entry)}
                        className="text-button"
                      >
                        Reintentar <Icon name="arrow" size={13} />
                      </button>
                    )
                  ) : (
                    <button
                      type="button"
                      disabled={busy || jobActive}
                      onClick={() => open(entry.id)}
                      className="text-button"
                    >
                      Abrir <Icon name="arrowUp" size={13} />
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={busy || jobActive}
                    onClick={() => remove(entry)}
                    className="text-button delete-button"
                  >
                    <Icon name="trash" size={12} />
                    Eliminar
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {pages > 1 && (
        <nav className="library-pages" aria-label="Páginas de la biblioteca">
          <button type="button" className="text-button" disabled={loading || page === 0}
            onClick={() => setPage(page - 1)}>
            Anterior
          </button>
          <span aria-live="polite">Página {page + 1} de {pages}</span>
          <button type="button" className="text-button" disabled={loading || page + 1 >= pages}
            onClick={() => setPage(page + 1)}>
            Siguiente
          </button>
        </nav>
      )}
    </section>
  );
}
