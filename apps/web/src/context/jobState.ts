import type { JobError, JobStatus, TranscriptResult } from "../api/types";

export const JOB_STORAGE_KEY = "videotranscriber-job-id";

export interface JobState {
  jobId: string | null;
  status: JobStatus | null;
  stageMessage: string;
  progressPercent: number;
  result: TranscriptResult | null;
  error: JobError | null;
  connectionMessage: string | null;
}

export type JobAction =
  | { type: "START_JOB"; jobId: string }
  | { type: "UPDATE_STATUS"; jobId: string; status: JobStatus; stageMessage: string; progressPercent: number; error: JobError | null }
  | { type: "SET_RESULT"; jobId: string; result: TranscriptResult; baseRevision?: string }
  | { type: "CONNECTION_ERROR"; jobId: string; message: string }
  | { type: "RESET"; jobId: string };

const initialState: JobState = {
  jobId: null, status: null, stageMessage: "", progressPercent: 0,
  result: null, error: null, connectionMessage: null,
};

export function restoreJob(storage: Pick<Storage, "getItem">): JobState {
  try {
    const jobId = storage.getItem(JOB_STORAGE_KEY);
    if (jobId && /^job_[A-Za-z0-9_-]{1,64}$/.test(jobId)) {
      return { ...initialState, jobId, status: "queued", stageMessage: "Recuperando la transcripción..." };
    }
  } catch { /* Storage may be disabled by the browser. */ }
  return initialState;
}

export function reducer(state: JobState, action: JobAction): JobState {
  // A request can finish after the user has selected another transcript.
  if (action.type !== "START_JOB" && action.jobId !== state.jobId) return state;
  switch (action.type) {
    case "START_JOB":
      // Selecting the same ID cannot trigger a new poll. Keep its current state.
      if (state.jobId === action.jobId) return state;
      return { ...initialState, jobId: action.jobId, status: "queued" };
    case "UPDATE_STATUS":
      return {
        ...state, status: action.status, stageMessage: action.stageMessage,
        progressPercent: action.progressPercent, error: action.error, connectionMessage: null,
      };
    case "SET_RESULT":
      if (action.baseRevision !== undefined && action.baseRevision !== state.result?.revision) return state;
      return { ...state, status: "completed", result: action.result, connectionMessage: null };
    case "CONNECTION_ERROR":
      return { ...state, connectionMessage: action.message };
    case "RESET":
      return initialState;
  }
}
