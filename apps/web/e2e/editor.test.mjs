// Built UI with deterministic responses. Never contact an actual server or open user data.
import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

test("switching jobs, cached links, tab drafts, conflicting saves and paginated history", async (t) => {
  const browser = await chromium.launch(
    process.env.PLAYWRIGHT_CHROMIUM ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM } : {},
  );
  t.after(() => browser.close());
  const page = await browser.newPage();
  const origin = "http://127.0.0.1:8187";
  const jobs = ["job_A", "job_B"].map((id) => ({
    id, source: `https://www.youtube.com/watch?v=abcdefghij${id.at(-1)}`,
    status: "completed", progress_percent: 100, error: null, stage_message: "Lista",
  }));
  const history = Array.from({ length: 21 }, (_, index) => ({
    ...jobs[0], id: index === 0 ? "job_A" : `job_${index}`, title: `Vídeo ${index}`,
    word_count: 2, source_type: "url", archived: index === 20,
  }));
  const result = (text, revision) => ({
    revision, text, language: "es", language_probability: 1, duration: 3, word_count: 2,
    profile: "balanced", segments: [{ start: 0, end: 3, text, words: [] }],
  });
  const results = { job_A: result("Texto A", "a1"), job_B: result("Texto B", "b1") };
  const patches = [];
  let release;
  const pending = new Promise((resolve) => { release = resolve; });
  await page.route("**/*", async (route) => {
    const request = route.request();
    const { origin: host, pathname, searchParams } = new URL(request.url());
    if (host !== origin) return route.abort();
    if (pathname === "/" || /^\/assets\/[\w-]+\.(js|css)$/.test(pathname)) {
      const path = pathname === "/" ? "/index.html" : pathname;
      return route.fulfill({ path: fileURLToPath(new URL(`../dist${path}`, import.meta.url)) });
    }
    if (pathname === "/api/jobs") {
      return route.fulfill({ json: request.method() === "POST" ? { ...jobs[0], cached: true } : jobs });
    }
    if (pathname === "/api/history/page") {
      const offset = Number(searchParams.get("offset"));
      const limit = Number(searchParams.get("limit"));
      const matches = history.filter((entry) => entry.title.includes(searchParams.get("q")));
      return route.fulfill({ json: { items: matches.slice(offset, offset + limit), total: matches.length } });
    }
    if (request.method() === "DELETE" && pathname.startsWith("/api/history/")) {
      history.splice(history.findIndex((entry) => entry.id === pathname.split("/").at(-1)), 1);
      return route.fulfill({ status: 204 });
    }
    if (pathname === "/api/summary/status") return route.fulfill({ json: { available: false } });
    const id = pathname.split("/")[3];
    if (pathname.endsWith("/summary")) return route.fulfill({ json: { state: "idle" } });
    if (pathname.endsWith("/result")) return route.fulfill({ json: results[id] });
    if (request.method() === "PATCH") {
      const { base_revision, segments } = request.postDataJSON();
      patches.push([id, base_revision]);
      if (base_revision !== results[id].revision) {
        return route.fulfill({ status: 409, json: { detail: "La transcripción cambió." } });
      }
      if (id === "job_A") await pending;
      results[id] = result(segments[0].text, base_revision + "x");
      return route.fulfill({ json: results[id] });
    }
    const job = jobs.find((entry) => entry.id === id);
    return job ? route.fulfill({ json: job }) : route.abort();
  });

  const select = (i) => page.locator(".queue-item").nth(i).click();
  const button = (name) => page.getByRole("button", { name, exact: true });
  const editor = page.locator(".segment-editor");
  const draft = (id) => page.evaluate((id) => sessionStorage.getItem(`videotranscriber:draft:${id}`), id);
  await page.goto(origin);
  await select(0);
  await page.getByText("Texto A", { exact: true }).waitFor();
  await select(0);
  await page.locator("#video-url").fill(jobs[0].source);
  await button("Transcribir vídeo").click();
  await page.waitForFunction(() => document.getElementById("video-url").value === "");
  await button("Corregir texto").click();
  await editor.fill("Editado A");
  await select(1);
  await page.getByText("Texto B", { exact: true }).waitFor();
  await select(0);
  assert.equal(await editor.inputValue(), "Editado A");
  await page.reload();
  assert.equal(await editor.inputValue(), "Editado A");
  assert.equal(await page.evaluate(() => JSON.stringify(localStorage).includes("Editado A")), false);

  const saving = page.waitForRequest((req) => req.method() === "PATCH");
  await button("Guardar cambios").click();
  await saving;
  await select(1);
  await page.getByText("Texto B", { exact: true }).waitFor();
  release();
  await page.waitForFunction(() => !sessionStorage.getItem("videotranscriber:draft:job_A"));
  assert.match(await page.locator(".transcript-text").innerText(), /Texto B/);
  await button("Corregir texto").click();
  await editor.fill("Editado B");
  results.job_B = result("Otra pestaña", "b2");
  await button("Guardar cambios").click();
  await page.locator(".draft-conflict").getByText(/Otra pestaña/).waitFor();
  assert.equal(await editor.inputValue(), "Editado B");
  assert.equal(await button("Guardar cambios").isDisabled(), true);
  assert.match(await draft("job_B"), /Editado B/);
  await button("Revisar mis cambios sobre la última versión").click();
  await button("Guardar cambios").click();
  // The textarea itself already contains "Editado B" before PATCH resolves.
  await editor.waitFor({ state: "detached" });
  await page.getByText("Editado B", { exact: true }).waitFor();
  assert.equal(await draft("job_B"), null);
  assert.deepEqual(patches, [["job_A", "a1"], ["job_B", "b1"], ["job_B", "b2"]]);

  await button("Siguiente").click();
  await page.getByText(/Versión anterior/).waitFor();
  const search = page.getByLabel("Buscar en el historial");
  await search.fill("Vídeo 19");
  await page.getByText("Vídeo 19", { exact: true }).waitFor();
  assert.equal(await page.locator(".library-item").count(), 1);
  await search.fill("");
  await button("Siguiente").click();
  await page.getByText("Vídeo 20", { exact: true }).waitFor();
  page.once("dialog", (dialog) => void dialog.accept());
  await button("Eliminar").click();
  await page.getByText("Vídeo 0", { exact: true }).waitFor();
  assert.equal(await page.locator(".library-item").count(), 20);
  assert.equal(await button("Siguiente").count(), 0);

  await select(0);
  await button("Corregir texto").click();
  await editor.fill("Para descartar");
  page.once("dialog", (dialog) => void dialog.accept());
  await button("Descartar borrador").click();
  await editor.waitFor({ state: "detached" });
  assert.equal(await draft("job_A"), null);
  await button("Corregir texto").click();
  await editor.fill("Para eliminar");
  page.once("dialog", (dialog) => void dialog.accept());
  await page.locator(".library-item").first().getByRole("button", { name: "Eliminar" }).click();
  await page.locator("#transcript").waitFor({ state: "detached" });
  assert.equal(await draft("job_A"), null);

  // Browsers can deny the storage getters themselves, not just reads and writes.
  await page.addInitScript(() => {
    for (const key of ["sessionStorage", "localStorage"]) {
      Object.defineProperty(window, key, { get() { throw new DOMException("Blocked", "SecurityError"); } });
    }
  });
  await page.reload();
  await select(0);
  await button("Corregir texto").click();
  await editor.fill("En memoria");
  await page.getByText(/solo está en memoria/).waitFor();
  await select(1);
  await page.getByText("Editado B", { exact: true }).waitFor();
  await select(0);
  assert.equal(await editor.inputValue(), "En memoria");
});
