const liveLog = document.getElementById("live-log");
const historyEl = document.getElementById("history");
const runPill = document.getElementById("run-pill");
const livePill = document.getElementById("live-pill");
let currentJobId = null;

function row(label, value) {
  return `<div><dt>${label}</dt><dd>${value ?? "—"}</dd></div>`;
}

function pillClass(ok) {
  return ok ? "ok" : "bad";
}

function fmtTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function appendLog(event) {
  if (!event) return;
  const item = document.createElement("li");
  const level = event.level || "info";
  item.innerHTML = `<span class="ts">${fmtTime(event.ts)}</span>`
    + `<span class="lvl ${level}">${level}</span>`
    + `<span class="${level} log-msg">${escapeHtml(event.message || "")}</span>`;
  liveLog.appendChild(item);
  liveLog.scrollTop = liveLog.scrollHeight;
}

function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

async function loadStatus() {
  const res = await fetch("/api/status");
  const data = await res.json();
  runPill.textContent = data.state === "running" ? "Running" : "Idle";
  runPill.className = `pill ${data.state === "running" ? "running" : "idle"}`;
  document.getElementById("container-status").innerHTML = [
    row("State", data.state),
    row("Scheduler", data.scheduler_enabled ? "enabled" : "manual only"),
    row("Current job", data.current_job ? `#${data.current_job.id} ${data.current_job.title}` : "none"),
    row("Last job", data.last_job ? `#${data.last_job.id} ${data.last_job.status}` : "none"),
  ].join("");
  const health = data.health || {};
  document.getElementById("dep-status").innerHTML = [
    row("Sonarr", health.sonarr?.ok ? `ok ${health.sonarr.version || ""}` : (health.sonarr?.error || "unavailable")),
    row("Radarr", health.radarr?.ok ? `ok ${health.radarr.version || ""}` : (health.radarr?.error || "unavailable")),
    row("Jev", health.jev?.configured ? "key configured" : "missing key"),
  ].join("");
  const queue = data.queue || {};
  document.getElementById("queue-status").innerHTML = [
    row("Sonarr", queue.sonarr ?? "—"),
    row("Radarr", queue.radarr ?? "—"),
    row("Total", queue.total ?? "—"),
    row("Queue error", queue.error || "none"),
  ].join("");
  renderWorkflows(data.workflows || [], data.state === "running");
  if (data.current_job) currentJobId = data.current_job.id;
}

function renderWorkflows(workflows, running) {
  const dry = document.getElementById("dry-run").checked;
  document.getElementById("workflow-list").innerHTML = workflows.map((wf) => `
    <div class="workflow">
      <div>
        <strong>${escapeHtml(wf.title)}</strong>
        <p>${escapeHtml(wf.description)}</p>
      </div>
      <button type="button" data-workflow="${wf.id}" ${running ? "disabled" : ""}>
        ${running ? "Running…" : "Start"}
      </button>
    </div>
  `).join("");
  document.querySelectorAll("[data-workflow]").forEach((button) => {
    button.addEventListener("click", () => startWorkflow(button.dataset.workflow, dry));
  });
}

async function startWorkflow(id, dryRun) {
  const res = await fetch("/api/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ workflow_id: id, dry_run: dryRun }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    appendLog({ ts: new Date().toISOString(), level: "error", message: err.detail || "Could not start job" });
    return;
  }
  const job = await res.json();
  currentJobId = job.id;
  await loadStatus();
  await loadHistory();
}

async function loadHistory() {
  const res = await fetch("/api/jobs");
  const jobs = await res.json();
  if (!jobs.length) {
    historyEl.innerHTML = `<p class="meta">No jobs have run yet.</p>`;
    return;
  }
  historyEl.innerHTML = jobs.map((job) => `
    <article class="job" data-job="${job.id}">
      <button type="button" class="job-head">
        <span>#${job.id} ${escapeHtml(job.title)} ${job.dry_run ? "(dry run)" : ""}</span>
        <span class="meta">${escapeHtml(job.status)} · ${fmtTime(job.started_at)}</span>
      </button>
      <div class="job-body"><p class="meta">Loading…</p></div>
    </article>
  `).join("");
  historyEl.querySelectorAll(".job-head").forEach((button) => {
    button.addEventListener("click", () => toggleJob(button.parentElement));
  });
}

async function toggleJob(article) {
  const open = article.classList.toggle("open");
  if (!open || article.dataset.loaded) return;
  const res = await fetch(`/api/jobs/${article.dataset.job}`);
  const job = await res.json();
  const actions = job.actions || [];
  const body = article.querySelector(".job-body");
  if (!actions.length) {
    body.innerHTML = `<p class="meta">No high-level actions. ${(job.events || []).length} log lines.</p>`
      + renderEvents(job.events || []);
  } else {
    body.innerHTML = actions.map((action) => `
      <div class="action" data-action="${action.id}">
        <button type="button" class="action-head">
          <span class="kind-${escapeHtml(action.kind)}">${escapeHtml(action.kind)}</span>
          <span>${escapeHtml(action.media_title || action.download_title || "download")}</span>
          <span class="meta">${escapeHtml(action.reason || action.status)}</span>
        </button>
        <div class="action-body"><p class="meta">Open to load the full operation log.</p></div>
      </div>
    `).join("");
    body.querySelectorAll(".action-head").forEach((button) => {
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        toggleAction(button.parentElement);
      });
    });
  }
  article.dataset.loaded = "1";
}

async function toggleAction(article) {
  const open = article.classList.toggle("open");
  if (!open || article.dataset.loaded) return;
  const res = await fetch(`/api/actions/${article.dataset.action}`);
  const action = await res.json();
  article.querySelector(".action-body").innerHTML = renderEvents(action.events || []);
  article.dataset.loaded = "1";
}

function renderEvents(events) {
  if (!events.length) return `<p class="meta">No log lines.</p>`;
  return `<ol class="log">${events.map((event) => `
    <li>
      <span class="ts">${fmtTime(event.ts)}</span>
      <span class="lvl ${event.level}">${event.level}</span>
      <span class="${event.level} log-msg">${escapeHtml(event.message || "")}</span>
    </li>
  `).join("")}</ol>`;
}

function connectStream() {
  const source = new EventSource("/api/stream");
  source.onopen = () => {
    livePill.textContent = "Live";
    livePill.className = "pill ok";
  };
  source.onerror = () => {
    livePill.textContent = "Reconnecting";
    livePill.className = "pill muted";
  };
  source.onmessage = async (message) => {
    const payload = JSON.parse(message.data);
    if (payload.type === "event" && payload.event) appendLog(payload.event);
    if (payload.type === "job" || payload.type === "status" || payload.type === "action") {
      await loadStatus();
      if (payload.type === "job" && payload.job && payload.job.status !== "running") {
        await loadHistory();
      }
    }
  };
}

document.getElementById("clear-live").addEventListener("click", () => { liveLog.innerHTML = ""; });
document.getElementById("refresh-history").addEventListener("click", loadHistory);
document.getElementById("dry-run").addEventListener("change", loadStatus);

loadStatus();
loadHistory();
connectStream();
setInterval(loadStatus, 8000);
