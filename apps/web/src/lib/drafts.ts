/** Only changed fields live in this tab. Never store a result, its URL or its audio. */
export interface TranscriptDraft {
  baseRevision: string;
  texts: Record<number, string>;
  names: Record<string, string>;
}

const key = (jobId: string) => `videotranscriber:draft:${jobId}`;
// If browser storage is full or disabled, switching jobs must still be safe.
const memory = new Map<string, TranscriptDraft>();

function isTextMap(value: unknown): value is Record<string, string> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    && Object.values(value).every((item) => typeof item === "string");
}

export function readDraft(jobId: string): TranscriptDraft | null {
  const cached = memory.get(jobId);
  if (cached) return cached;
  try {
    const saved = JSON.parse(sessionStorage.getItem(key(jobId)) ?? "null");
    if (typeof saved?.baseRevision === "string" && isTextMap(saved.names)
      && isTextMap(saved.texts) && Object.keys(saved.texts).every((i) => /^\d+$/.test(i))) {
      return saved;
    }
  } catch { /* Invalid or unavailable session storage. */ }
  return null;
}

export function removeDraft(jobId: string, saved?: TranscriptDraft) {
  // A slow save must not erase a newer draft made after reopening this job.
  if (saved && JSON.stringify(saved) !== JSON.stringify(readDraft(jobId))) return;
  memory.delete(jobId);
  try { sessionStorage.removeItem(key(jobId)); } catch { /* Storage unavailable. */ }
}

export function writeDraft(jobId: string, draft: TranscriptDraft): boolean {
  try {
    sessionStorage.setItem(key(jobId), JSON.stringify(draft));
    memory.delete(jobId);
    return true;
  } catch {
    removeDraft(jobId);
    memory.set(jobId, draft);
    return false;
  }
}

export function hasChanges(draft: TranscriptDraft): boolean {
  return Object.keys(draft.texts).length > 0 || Object.keys(draft.names).length > 0;
}
