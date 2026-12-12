import assert from "node:assert/strict";
import test from "node:test";

import { hasChanges, readDraft, removeDraft, writeDraft } from "../src/lib/drafts.ts";

const draft = { baseRevision: "r1", texts: { 0: "Reunión" }, names: { "Hablante 1": "Ana" } };

function fakeSession(t) {
  const data = new Map();
  const previous = Object.getOwnPropertyDescriptor(globalThis, "sessionStorage");
  Object.defineProperty(globalThis, "sessionStorage", {
    configurable: true,
    value: {
      getItem: (key) => data.get(key) ?? null,
      setItem: (key, value) => data.set(key, value),
      removeItem: (key) => data.delete(key),
    },
  });
  t.after(() => {
    if (previous) Object.defineProperty(globalThis, "sessionStorage", previous);
    else delete globalThis.sessionStorage;
  });
  return data;
}

test("tab drafts are isolated by job, contain just edits and are removed independently", (t) => {
  const data = fakeSession(t);
  assert.equal(hasChanges({ texts: {}, names: {} }), false);
  assert.equal(hasChanges(draft), true);
  assert.equal(writeDraft("job_A", draft), true);
  assert.deepEqual([...data.values()], [JSON.stringify(draft)]);
  assert.deepEqual(readDraft("job_A"), draft);
  assert.equal(readDraft("job_B"), null);
  writeDraft("job_B", draft);
  removeDraft("job_A");
  assert.equal(readDraft("job_A"), null);
  assert.deepEqual(readDraft("job_B"), draft);
});

test("an earlier save cannot clear a newer draft, malformed storage is ignored", (t) => {
  const data = fakeSession(t);
  const newer = { ...draft, texts: { 0: "Corrección nueva" } };
  writeDraft("job_A", newer);
  removeDraft("job_A", draft);
  assert.deepEqual(readDraft("job_A"), newer);
  const [key] = data.keys();
  for (const invalid of ["{", "null", JSON.stringify({ ...draft, names: { Ana: 4 } })]) {
    data.set(key, invalid);
    assert.equal(readDraft("job_A"), null);
  }
  writeDraft("job_A", draft);
  removeDraft("job_A", draft);
  assert.equal(data.size, 0);
});

test("full session storage falls back to memory until save or discard", (t) => {
  const data = fakeSession(t);
  writeDraft("job_A", draft);
  sessionStorage.setItem = () => { throw Error("full"); };
  const updated = { ...draft, names: {} };
  assert.equal(writeDraft("job_A", updated), false);
  assert.equal(data.size, 0);
  assert.deepEqual(readDraft("job_A"), updated);
  removeDraft("job_A");
  assert.equal(readDraft("job_A"), null);
});
