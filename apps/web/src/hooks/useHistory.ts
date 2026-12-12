import { useCallback, useEffect, useState } from "react";

import { getJson } from "../api/client";
import type { HistoryPage } from "../api/types";

const PAGE_SIZE = 20;

export function useHistory() {
  const [query, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [data, setData] = useState<HistoryPage>({ items: [], total: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);

  const refresh = useCallback(() => {
    setRevision((value) => value + 1);
  }, []);

  const setQuery = (text: string) => {
    setPage(0);
    setSearch(text);
  };

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    const timer = setTimeout(() => {
      const params = new URLSearchParams({
        q: query, offset: String(page * PAGE_SIZE), limit: String(PAGE_SIZE),
      });
      getJson<HistoryPage>(`/api/history/page?${params}`, controller.signal)
        .then((next) => {
          if (controller.signal.aborted) return;
          // Deleting the only item on the last page can remove that page.
          const lastPage = Math.max(0, Math.ceil(next.total / PAGE_SIZE) - 1);
          if (page > lastPage) {
            setPage(lastPage);
            return;
          }
          setData(next);
          setError(null);
          setLoading(false);
        })
        .catch((err) => {
          if (controller.signal.aborted) return;
          setError(err instanceof Error ? err.message : "No se pudo cargar el historial");
          setLoading(false);
        });
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query, page, revision]);

  return {
    query, setQuery, page, setPage, pages: Math.ceil(data.total / PAGE_SIZE),
    entries: data.items, total: data.total, refresh, error, loading,
  };
}
