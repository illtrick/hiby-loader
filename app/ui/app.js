/* HiBy Loader UI. Views: paste -> review -> job. Backend = pywebview js_api;
   backend pushes CustomEvents named py:<event> (see api.py). */
"use strict";

const $ = (id) => document.getElementById(id);
const views = ["paste", "review", "job"];
let resolved = null;      // last payload from resolve_link / expand_release
let jobRows = {};         // sid -> status cell
let jobTotal = 0;
const fmt = (ms) => { const s = Math.round(ms / 1000); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
const fsSafe = (s) => (s.replace(/[\\/:*?"<>|]/g, "_").trim().replace(/[. ]+$/, "") || "_");
const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
const gb = (n) => (n / 1e9).toFixed(1) + " GB";

const STATUS = {   // label + icon class per backend status (icon + label, never color alone)
  waiting:     { label: "waiting",        kind: "idle" },
  searching:   { label: "searching…",     kind: "spin" },
  needs_pick:  { label: "needs your pick", kind: "warn", icon: "!" },
  downloading: { label: "downloading",    kind: "spin", bar: true },
  tagging:     { label: "tagging…",       kind: "spin" },
  lyrics:      { label: "lyrics…",        kind: "spin" },
  copying:     { label: "copying to Micro SD Card…", kind: "spin" },
  done:        { label: "done",           kind: "ok",  icon: "✓" },
  failed:      { label: "failed",         kind: "err", icon: "✕" },
  skipped:     { label: "skipped",        kind: "idle", icon: "–" },
};

function show(view) {
  views.forEach(v => $("view-" + v).classList.toggle("hidden", v !== view));
  const order = views.indexOf(view);
  document.querySelectorAll("#steps .step").forEach(el => {
    const i = views.indexOf(el.dataset.step);
    el.classList.toggle("here", i === order);
    el.classList.toggle("past", i < order);
  });
}
function toast(msg, ok = false) {
  const box = document.createElement("div");
  box.className = "toast" + (ok ? " ok" : "");
  box.textContent = msg;
  $("toasts").appendChild(box);
  setTimeout(() => box.remove(), 6500);
}
function api() { return window.pywebview.api; }

/* surface silent failures instead of dying quietly */
function reportUiError(message, where) {
  try { toast("UI error: " + message); } catch (_) {}
  try { window.pywebview?.api?.log_client_error(String(message), where || ""); } catch (_) {}
}
window.onerror = (msg, src, line, col, err) => reportUiError(msg, `${src || ""}:${line} ${err?.stack || ""}`);
window.onunhandledrejection = (e) => reportUiError(e.reason?.message || e.reason, e.reason?.stack || "promise");

/* ---------- card chip + capacity ---------- */
function renderCard(state) {
  const c = state.card;
  $("eject").hidden = !(c && c.removable && c.free != null);
  if (!c) {
    $("cardpath").textContent = "Choose Micro SD Card folder…";
    $("cardstats").textContent = "";
    $("cap-meter").hidden = true;
    return;
  }
  $("cardpath").textContent = c.path;
  const st = c.stats;
  $("cardstats").textContent = st ? `${st.artists} artists · ${st.tracks} tracks` : "";
  if (c.free != null && c.total) {
    const usedFrac = 1 - c.free / c.total;
    $("cap-meter").hidden = false;
    const fill = $("cap-fill");
    fill.style.width = `${(usedFrac * 100).toFixed(1)}%`;
    fill.classList.toggle("hot", usedFrac > 0.9);
    $("cap-label").textContent = `${gb(c.free)} free`;
    $("cardchip").title = `${gb(c.total - c.free)} used of ${gb(c.total)} — click to change Micro SD Card`;
  } else {
    $("cap-meter").hidden = true;
  }
}
async function refreshCard() {
  const st = await api().get_state();
  renderCard(st);
  if (st.version) $("ver").textContent = "HiBy Loader v" + st.version;
}

/* ---------- self-update ---------- */
async function checkUpdatesUi() {
  const link = $("chk-updates");
  link.textContent = "Checking…";
  let r;
  try { r = await api().check_updates(); }
  finally { link.textContent = "Check for updates"; }
  const yt = r.yt_dlp, app = r.app;
  const rows = [];
  rows.push(`<div class="upd-row"><span>HiBy Loader</span><span>` +
    (app.update_available
      ? `<span class="cur">${esc(app.current)}</span> → <span class="new">${esc(app.latest)}</span>`
        + (app.size ? ` <span class="cur">(${mb(app.size)})</span>` : "")
      : app.note ? `<span class="cur">${esc(app.current)} — ${esc(app.note)}</span>`
      : `<span class="cur">${esc(app.current)} — up to date</span>`) + `</span></div>`);
  rows.push(`<div class="upd-row"><span>Downloader (yt-dlp)</span><span>` +
    (yt.error ? `<span class="cur">${esc(yt.error)}</span>`
     : yt.update_available ? `<span class="cur">${esc(yt.current)}</span> → <span class="new">${esc(yt.latest)}</span>`
     : `<span class="cur">${esc(yt.current)} — up to date</span>`) + `</span></div>`);
  if (app.update_available && app.notes) rows.push(`<div class="upd-notes">${notesText(app.notes)}</div>`);
  if (app.install_note) rows.push(`<p class="upd-note">${esc(app.install_note)}</p>`);
  const doApp = app.update_available && app.can_install;
  const label = doApp ? `Update HiBy Loader to ${app.latest}`
              : yt.update_available ? `Update yt-dlp to ${yt.latest}` : "Close";
  if (!await confirmModal("Updates", rows.join(""), label)) return;
  if (doApp) return updateApp(app);
  if (!yt.update_available) return;
  toast("Updating yt-dlp…", true);
  const out = await api().update_ytdlp();
  out.error ? toast(out.error)
            : toast(`yt-dlp ${out.version} active — no restart needed`, true);
}

/* release notes are markdown; show them as tidy plain text */
function notesText(md) {
  return esc(md.replace(/\r/g, "").replace(/^#+\s*/gm, "").replace(/\*\*|`/g, "")
              .replace(/^\s*[-*]\s+/gm, "• ").trim());
}

/* modal with a bar and no buttons, while the download runs */
function progressModal(title) {
  $("modal-title").textContent = title;
  $("modal-body").innerHTML = `<div class="upd-bar"><div id="upd-fill"></div></div><div id="upd-label" class="upd-note">Starting…</div>`;
  $("modal-ok").hidden = true;
  $("modal-cancel").hidden = true;
  $("modal-wrap").classList.remove("hidden");
  return {
    set(pct, text) { $("upd-fill").style.width = `${pct}%`; $("upd-label").textContent = text; },
    close() { $("modal-wrap").classList.add("hidden"); $("modal-ok").hidden = false; $("modal-cancel").hidden = false; },
  };
}

async function updateApp(app) {
  const pm = progressModal(`Downloading HiBy Loader ${app.latest}`);
  const onProgress = (e) => pm.set(e.detail.pct,
    e.detail.stage === "unpacking" ? "Checking and unpacking…" : `${e.detail.pct.toFixed(0)}% of ${mb(app.size)}`);
  window.addEventListener("py:app_update_progress", onProgress);
  let out;
  try { out = await api().download_app_update(); }
  finally { window.removeEventListener("py:app_update_progress", onProgress); pm.close(); }
  if (out.error) return toast(out.error);
  const go = await confirmModal(`HiBy Loader ${out.version} is ready`,
    `<p>HiBy Loader will close and reopen as version ${esc(out.version)}.</p>
     <p class="upd-note">Your Micro SD Card setting, logs and yt-dlp updates are kept. If the new
     version doesn't start, the current one is put back automatically.</p>`,
    "Restart and update", "Later");
  if (!go) return toast("The update is downloaded — use Check for updates to install it", true);
  const res = await api().install_app_update();
  if (res.error) return toast(res.error);
  $("modal-title").textContent = "Updating…";
  $("modal-body").innerHTML = `<p>HiBy Loader is restarting as version ${esc(out.version)}.</p>`;
  $("modal-ok").hidden = true;
  $("modal-cancel").hidden = true;
  $("modal-wrap").classList.remove("hidden");
}

$("chk-updates").onclick = (e) => { e.preventDefault(); checkUpdatesUi(); };
$("open-logs").onclick = (e) => { e.preventDefault(); openLogs(); };

window.addEventListener("py:update_available", (e) => {
  const d = e.detail;
  toast(`${d.component} ${d.latest} is available (you have ${d.current}) — use Check for updates below the link box`, true);
});
$("eject").onclick = async () => {
  const btn = $("eject");
  btn.disabled = true;
  try {
    const out = await api().eject_card();
    if (out.error) return toast(out.error);
    stopPlayback();
    $("cardpath").textContent = "Micro SD Card ejected";
    $("cardstats").textContent = "safe to remove";
    $("cap-meter").hidden = true;
    btn.hidden = true;
    toast("Micro SD Card ejected — safe to remove", true);
    if (!$("view-library").classList.contains("hidden")) setMode("add");
  } finally {
    btn.disabled = false;
  }
};

$("cardchip").onclick = async () => {
  try {
    const out = await api().pick_card_folder();
    if (out.error) return toast(out.error);
    if (!out.cancelled) renderCard(out);
  } catch (err) {
    toast("Folder picker failed: " + err);
  }
};

/* ---------- paste ---------- */
async function loadLink() {
  const text = $("linkbox").value.trim();
  if (!text) return;
  $("paste-error").classList.add("hidden");
  $("releases").classList.add("hidden");
  const btn = $("loadlink");
  btn.disabled = true;
  btn.textContent = "Loading…";
  try {
    const out = await api().resolve_link(text);
    if (out.error) {
      $("paste-error").textContent = out.error + (out.retryable ? " — try again in a moment." : "");
      $("paste-error").classList.remove("hidden");
      return;
    }
    if (out.kind === "artist") renderArtist(out.payload);
    else renderReview(out.payload);
  } finally {
    btn.disabled = false;
    btn.textContent = "Load";
  }
}
$("loadlink").onclick = loadLink;
$("linkbox").addEventListener("keydown", (e) => { if (e.key === "Enter") loadLink(); });

function renderArtist(p) {
  const box = $("releases");
  box.innerHTML = `<h3>${esc(p.name)}</h3><p class="hint">Pick a release to review its tracks.</p>`;
  [["ALBUM", "Albums"], ["COMPILATION", "Compilations"], ["SINGLE", "Singles & EPs"]].forEach(([kind, label]) => {
    const rels = p.releases.filter(r => r.kind === kind);
    if (!rels.length) return;
    const h = document.createElement("div");
    h.className = "sect";
    h.textContent = label;
    box.appendChild(h);
    const grid = document.createElement("div");
    grid.className = "grid";
    rels.forEach(rel => {
      const d = document.createElement("div");
      d.className = "rel";
      d.title = rel.name;
      d.innerHTML = `${rel.art_url ? `<img src="${rel.art_url}" loading="lazy" alt="">` : `<div class="noart">♪</div>`}
        <div class="nm">${esc(rel.name)}</div><div class="yr">${rel.year || ""}</div>`;
      d.onclick = async () => {
        d.classList.add("busy");
        const out = await api().expand_release(rel.spotify_id);
        d.classList.remove("busy");
        if (out.error) return toast(out.error);
        renderReview(out.payload);
      };
      grid.appendChild(d);
    });
    box.appendChild(grid);
  });
  box.classList.remove("hidden");
}

/* ---------- review ---------- */
function renderReview(p) {
  resolved = p;
  $("rev-name").textContent = p.name + (p.year ? ` · ${p.year}` : "");
  $("rev-art").src = p.art_url || "";
  $("rev-art").classList.toggle("hidden", !p.art_url);
  $("rev-artist").value = p.suggested_artist_folder || p.album_artist || "";
  $("rev-album").value = p.name;
  $("rev-warning").classList.toggle("hidden", !p.truncated);
  if (p.truncated) $("rev-warning").textContent =
    "Spotify's public interface caps playlists at 100 tracks — longer playlists are truncated. " +
    "Split the playlist or paste album links for full coverage.";
  const tb = $("rev-tracks").querySelector("tbody");
  tb.innerHTML = "";
  p.tracks.forEach((t, i) => {
    // Default checks: certain dupes unchecked; track-link payloads check only the linked track.
    const checked = p.selected_sid ? (t.spotify_id === p.selected_sid && t.dupe !== "certain")
                                   : (t.dupe !== "certain");
    const pill = t.dupe === "certain" ? `<span class="pill on-card">on Micro SD Card</span>`
               : t.dupe === "maybe" ? `<span class="pill maybe" title="${esc(t.dupe_of)}">possible duplicate</span>` : "";
    const tr = document.createElement("tr");
    tr.className = checked ? "" : "unchecked";
    tr.innerHTML = `
      <td class="chk"><input type="checkbox" data-i="${i}" ${checked ? "checked" : ""}></td>
      <td class="num">${t.number}</td>
      <td>${esc(t.title)}${pill}</td>
      <td class="art-td">${esc(t.artists.join(", "))}</td>
      <td class="dur">${fmt(t.duration_ms)}</td>`;
    tr.onclick = (e) => {                              // row click toggles
      if (e.target.tagName !== "INPUT") {
        const cb = tr.querySelector("input");
        cb.checked = !cb.checked;
        updatePath();
      }
    };
    tb.appendChild(tr);
  });
  const updatePath = () => {
    const boxes = [...tb.querySelectorAll("input")];
    boxes.forEach(cb => cb.closest("tr").classList.toggle("unchecked", !cb.checked));
    const n = boxes.filter(cb => cb.checked).length;
    $("rev-path").textContent = `Music\\${fsSafe($("rev-artist").value)}\\${fsSafe($("rev-album").value)}\\`;
    $("rev-count").textContent = `${n} of ${boxes.length} tracks selected`;
    $("rev-confirm").disabled = !n;
    $("rev-confirm").textContent = n ? `Download ${n} track${n === 1 ? "" : "s"}` : "Download";
    $("rev-toggle").textContent = boxes.every(cb => cb.checked) ? "Uncheck all" : "Check all";
  };
  $("rev-artist").oninput = updatePath;
  $("rev-album").oninput = updatePath;
  tb.onchange = updatePath;
  $("rev-toggle").onclick = () => {
    const boxes = [...tb.querySelectorAll("input")];
    const target = !boxes.every(cb => cb.checked);
    boxes.forEach(cb => cb.checked = target);
    updatePath();
  };
  updatePath();
  show("review");
}
$("rev-back").onclick = () => show("paste");
$("rev-confirm").onclick = async () => {
  const tb = $("rev-tracks").querySelector("tbody");
  const checked = [...tb.querySelectorAll("input:checked")].map(cb => resolved.tracks[+cb.dataset.i]);
  if (!checked.length) return;
  const plan = {
    artist_folder: $("rev-artist").value,
    album_folder: $("rev-album").value,
    album_artist: resolved.album_artist || $("rev-artist").value,
    year: resolved.year, genre: "", art_url: resolved.art_url, label: null,
    tracks: checked.map(t => ({ spotify_id: t.spotify_id, title: t.title,
      artists: t.artists, duration_ms: t.duration_ms, number: t.number })),
  };
  renderJob(plan, resolved.art_url);
  const out = await api().start_job(plan);
  if (out.error) { toast(out.error); show("review"); }
};

/* ---------- job ---------- */
function statusCell(cell, status, pct, note, detail) {
  cell.title = status === "failed" && detail ? `${detail}\n\nRight-click for options` : "";
  const s = STATUS[status] || { label: status, kind: "idle" };
  const icon = s.kind === "spin" ? `<span class="spin"></span>`
             : `<span class="sticon ${s.kind}">${s.icon || "○"}</span>`;
  const bar = (s.bar && pct != null)
    ? ` <span class="mini"><i style="width:${pct.toFixed(0)}%"></i></span>` : "";
  const cls = status === "done" ? "done" : status === "failed" ? "failed"
            : status === "needs_pick" ? "needs" : "";
  cell.innerHTML = `<span class="stwrap">${icon}<span class="stlabel ${cls}">${esc(s.label)}${bar}${note ? ` — ${esc(note)}` : ""}</span></span>`;
  cell.dataset.status = status;
}

let jobTracks = {};       // sid -> {title, duration_ms}; pick cards need it after a reload

function renderJob(plan, artUrl) {
  jobRows = {};
  jobTracks = {};
  jobTotal = plan.tracks.length;
  $("job-title").textContent = `${plan.artist_folder} — ${plan.album_folder}`;
  $("job-art").src = artUrl || "";
  $("job-art").classList.toggle("hidden", !artUrl);
  $("job-count").textContent = `0 / ${jobTotal}`;
  $("job-bar-fill").style.width = "0%";
  const tb = $("job-tracks").querySelector("tbody");
  tb.innerHTML = "";
  $("picks").innerHTML = "";
  $("job-summary").classList.add("hidden");
  $("job-new").classList.add("hidden");
  $("job-cancel").disabled = false;
  plan.tracks.forEach(t => {
    const tr = document.createElement("tr");
    tr.dataset.sid = t.spotify_id;
    tr.innerHTML = `<td class="num">${t.number}</td><td>${esc(t.title)}</td><td class="st"></td>`;
    tb.appendChild(tr);
    const cell = tr.querySelector(".st");
    statusCell(cell, "waiting");
    jobRows[t.spotify_id] = cell;
    jobTracks[t.spotify_id] = { title: t.title, duration_ms: t.duration_ms };
  });
  show("job");
}

const fmtNote = (status, note) => note && status !== "done" ? note : note?.replace("lyrics: ", "♪ ");

/* The page can reload mid-job (and the backend job keeps running), so the job
   view is rebuilt from the backend's snapshot rather than living only in JS. */
function rehydrateJob(job) {
  renderJob({ artist_folder: job.artist_folder, album_folder: job.album_folder,
              tracks: job.tracks.map(t => ({ spotify_id: t.sid, title: t.title,
                number: t.number, duration_ms: t.duration_ms })) }, job.art_url);
  job.tracks.forEach(t => statusCell(jobRows[t.sid], t.status, null, fmtNote(t.status, t.note), t.detail));
  updateBar();
  job.picks.forEach(p => renderPick(p.sid, p.candidates));
  $("view-job").dataset.active = "1";
  if (!job.active) renderSummary(job.summary);
}

function updateBar() {
  const finished = Object.values(jobRows)
    .filter(c => ["done", "failed", "skipped"].includes(c.dataset.status)).length;
  $("job-count").textContent = `${finished} / ${jobTotal}`;
  $("job-bar-fill").style.width = `${jobTotal ? (100 * finished / jobTotal) : 0}%`;
}

window.addEventListener("py:job_progress", (e) => {
  const d = e.detail, cell = jobRows[d.sid];
  if (!cell) return;
  statusCell(cell, d.status, d.pct, fmtNote(d.status, d.note), d.detail);
  updateBar();
});

window.addEventListener("py:needs_pick", (e) => renderPick(e.detail.sid, e.detail.candidates));

function renderPick(sid, candidates) {
  const d = { sid, candidates };
  if ($("picks").querySelector(`[data-sid="${CSS.escape(sid)}"]`)) return;   // already shown
  const want = jobTracks[d.sid];
  const box = document.createElement("div");
  box.className = "pick";
  box.dataset.sid = d.sid;
  box.innerHTML = `<div class="pick-title">Pick a source${want ? ` for “${esc(want.title)}”` : ""}</div>`;
  d.candidates.forEach(c => {
    const delta = want && c.duration ? c.duration - Math.round(want.duration_ms / 1000) : null;
    const row = document.createElement("div");
    row.className = "cand";
    row.innerHTML = `<div class="meta">${esc(c.title)}<br>
        <span class="delta">${esc(c.uploader)} · ${c.duration}s${delta === null ? "" : ` (${delta >= 0 ? "+" : ""}${delta}s vs Spotify)`} · score ${c.score}</span></div>`;
    const open = document.createElement("button");
    open.textContent = "Preview";
    open.onclick = () => api().open_external(c.url);
    const choose = document.createElement("button");
    choose.textContent = "Use this";
    choose.className = "primary";
    choose.onclick = () => { api().choose_candidate(d.sid, c.url); box.remove(); };
    row.append(open, choose);
    box.appendChild(row);
  });
  const custom = document.createElement("div");
  custom.className = "row";
  custom.innerHTML = `<input type="text" placeholder="…or paste a YouTube URL">`;
  const use = document.createElement("button");
  use.textContent = "Use URL";
  use.onclick = () => { const v = custom.querySelector("input").value.trim();
    if (v) { api().choose_candidate(d.sid, v); box.remove(); } };
  const skip = document.createElement("button");
  skip.textContent = "Skip track";
  skip.onclick = () => { api().choose_candidate(d.sid, ""); box.remove(); };
  custom.append(use, skip);
  box.appendChild(custom);
  $("picks").appendChild(box);
}

window.addEventListener("py:job_done", (e) => {
  renderSummary(e.detail);
  refreshCard();                                    // card stats + capacity include the new tracks
  if (!e.detail.failed) toast("Job finished — files verified on Micro SD Card", true);
});

function renderSummary(s) {
  updateBar();
  const sum = $("job-summary");
  const failures = s.failures || [];
  const groups = failures.map(f =>
    `<li><b>${f.count} × ${esc(f.message)}</b> — ${esc(f.hint)}</li>`).join("");
  sum.innerHTML = `<strong>${s.failed ? "Finished with problems." : "All done."}</strong>
    ${s.done} downloaded · ${s.skipped} skipped · ${s.failed} failed`
    + (groups ? `<ul class="fail-groups">${groups}</ul>` : "")
    + `<div class="sum-actions">`
    + (s.failed ? `<button id="sum-retry" class="primary">Retry ${s.failed} failed</button>` : "")
    + (failures.some(f => f.code === "BLOCKED") ? `<button id="sum-upd">Check for updates</button>` : "")
    + `<a id="sum-logs" href="#">Open logs</a>`
    + (s.failed ? `<span class="sum-tip">Right-click a failed track for more options.</span>` : "")
    + `</div>`;
  if ($("sum-retry")) $("sum-retry").onclick = async () => {
    const out = await api().retry_failed();
    if (out.error) return toast(out.error);
    if (out.count) jobResumed();
  };
  if ($("sum-upd")) $("sum-upd").onclick = () => checkUpdatesUi();
  $("sum-logs").onclick = (ev) => { ev.preventDefault(); openLogs(); };
  sum.classList.toggle("has-fails", !!s.failed);
  sum.classList.remove("hidden");
  $("job-cancel").disabled = true;
  $("job-new").classList.remove("hidden");
}

/* a retry makes a finished job live again until job_done fires once more */
function jobResumed() {
  $("job-summary").classList.add("hidden");
  $("job-cancel").disabled = false;
  $("job-new").classList.add("hidden");
}

async function openLogs() {
  const out = await api().open_logs();
  if (out.error) toast(out.error);
}

window.addEventListener("py:toast", (e) =>
  toast(e.detail.error || e.detail.message || JSON.stringify(e.detail), !!e.detail.ok));

$("job-cancel").onclick = () => { $("job-cancel").disabled = true; api().cancel_job(); };
$("job-new").onclick = () => { api().dismiss_job(); $("view-job").dataset.active = "0"; $("linkbox").value = ""; $("releases").classList.add("hidden"); show("paste"); $("linkbox").focus(); };

/* ---------- track recovery: right-click a job row ---------- */
async function retryTrack(sid, url = "") {
  const out = await api().retry_track(sid, url);
  if (out.error) return toast(out.error);
  jobResumed();
}

async function retryWithUrl(sid) {
  const t = jobTracks[sid];
  const url = await inputModal(`Retry “${t ? t.title : "track"}” from a YouTube link`, "", "Retry",
    () => "Paste a video link (from Search on YouTube). It's downloaded as-is, with no fallback.",
    "https://www.youtube.com/watch?v=…");
  if (url) retryTrack(sid, url);
}

async function showDetails(sid) {
  const out = await api().track_details(sid);
  if (out.error) return toast(out.error);
  const body = (out.hint ? `<p class="detail-hint">${esc(out.hint)}</p>` : "")
    + `<pre class="details">${esc(out.text)}</pre>`;
  if (await confirmModal("Track details", body, "Copy", "Close")) {
    const r = await api().copy_text(out.text);
    r.ok ? toast("Details copied", true) : toast("Couldn't copy — select the text instead");
  }
}

function openRowMenu(sid, x, y) {
  const status = jobRows[sid]?.dataset.status;
  const canRetry = status === "failed" || status === "skipped";
  const items = canRetry
    ? [["Retry", () => retryTrack(sid)],
       ["Retry with YouTube URL…", () => retryWithUrl(sid)],
       ["Search on YouTube", () => api().search_youtube(sid)],
       null,
       ["Show details", () => showDetails(sid)]]
    : [["Show details", () => showDetails(sid)]];
  const m = $("ctxmenu");
  m.innerHTML = "";
  items.forEach(it => {
    if (!it) { m.appendChild(document.createElement("hr")); return; }
    const b = document.createElement("button");
    b.textContent = it[0];
    b.onclick = () => { closeRowMenu(); it[1](); };
    m.appendChild(b);
  });
  m.classList.remove("hidden");
  const r = m.getBoundingClientRect();
  m.style.left = `${Math.min(x, window.innerWidth - r.width - 8)}px`;
  m.style.top = `${Math.min(y, window.innerHeight - r.height - 8)}px`;
}
function closeRowMenu() { $("ctxmenu").classList.add("hidden"); }
window.addEventListener("mousedown", (e) => { if (!e.target.closest("#ctxmenu")) closeRowMenu(); });
window.addEventListener("keydown", (e) => { if (e.key === "Escape") closeRowMenu(); });
window.addEventListener("scroll", closeRowMenu, true);
window.addEventListener("blur", closeRowMenu);

/* Right-click: the app's own menu on job rows; the native menu (trimmed to
   Cut/Copy/Paste/Select all in main.py) only in text fields. The page-level
   WebView2 menu offers Refresh/Back, and a reload mid-job used to wipe the
   job view (2026-12-17: rows blank, "0 / 0", job still running). */
document.addEventListener("contextmenu", (e) => {
  if (e.target.closest("input, textarea, [contenteditable='true']")) return;
  e.preventDefault();
  const row = e.target.closest("#job-tracks tr[data-sid]");
  if (row) openRowMenu(row.dataset.sid, e.clientX, e.clientY);
});

/* ================= Library mode ================= */

const lib = { port: 0, artists: [], health: null, artist: null, albums: [],
              level: "artists", album: null, filter: "" };
const player = { queue: [], idx: -1, rel: null, meta: null, lyrics: null, line: -1 };
const audio = $("player");

function setMode(mode) {
  $("mode-add").classList.toggle("active", mode === "add");
  $("mode-library").classList.toggle("active", mode === "library");
  $("steps").classList.toggle("hidden", mode === "library");
  if (mode === "library") {
    views.forEach(v => $("view-" + v).classList.add("hidden"));
    $("view-library").classList.remove("hidden");
    openLibrary();
  } else {
    $("view-library").classList.add("hidden");
    show($("view-job").dataset.active === "1" ? "job" : "paste");
  }
  setLyrics(false);            // navigating between modes closes the lyrics panel
}
$("mode-add").onclick = () => setMode("add");
$("mode-library").onclick = () => setMode("library");

const libUrl = (rel) => `http://127.0.0.1:${lib.port}/` +
  rel.replace(/\\/g, "/").split("/").map(encodeURIComponent).join("/");

async function openLibrary(force = false) {
  const out = force ? await api().rescan_library() : await api().open_library();
  if (out.error) return toast(out.error);
  lib.port = out.server_port;
  lib.artists = out.artists;
  lib.health = out.health;
  if (lib.level === "tracks" && lib.artist) {      // refresh current album view
    const alb = await api().get_album(lib.artist);
    if (!alb.error) { lib.albums = alb.albums; }
    if (!lib.albums.some(a => a.name === lib.album)) lib.level = "albums";
    if (!lib.artists.some(a => a.name === lib.artist)) lib.level = "artists";
  }
  renderLibrary();
}
$("rescan").onclick = async () => {
  const btn = $("rescan");
  btn.disabled = true;
  btn.textContent = "Scanning…";
  try {
    await openLibrary(true);
    refreshCard();
  } finally {
    btn.disabled = false;
    btn.textContent = "⟳ Rescan";
  }
};

window.addEventListener("py:library_refreshed", () => {
  refreshCard();
  if (!$("view-library").classList.contains("hidden")) openLibrary();
});
$("libsearch").oninput = () => { lib.filter = $("libsearch").value.toLowerCase(); renderLibrary(); };

function crumb() {
  const parts = [`<a data-l="artists">Library</a>`];
  if (lib.level !== "artists" && lib.artist)
    parts.push(`<a data-l="albums">${esc(lib.artist)}</a>`);
  if (lib.level === "tracks" && lib.album)
    parts.push(`<span class="here">${esc(lib.album)}</span>`);
  else
    parts[parts.length - 1] = parts[parts.length - 1]
      .replace("<a ", '<span class="here" ').replace("</a>", "</span>");
  $("crumb").innerHTML = parts.join('<span class="sep">/</span>');
  $("crumb").querySelectorAll("a").forEach(a => a.onclick = () => {
    lib.level = a.dataset.l;
    $("libsearch").value = ""; lib.filter = "";
    setLyrics(false);          // navigating closes the lyrics panel
    renderLibrary();
  });
}

function renderLibrary() {
  crumb();
  $("health").classList.toggle("hidden", lib.level !== "artists");
  if (lib.level !== "tracks") $("libhead").innerHTML = "";
  if (lib.level === "artists") { renderHealth(); renderArtists(); }
  else if (lib.level === "albums") renderAlbums();
  else renderTracks();
}

function renderHealth() {
  const h = lib.health;
  if (!h) return;
  const chips = [];
  const chip = (n, label, extra = "") =>
    `<span class="hchip ${n ? "bad" : "good"}">${n ? "⚠" : "✓"} ${n || "no"} ${label}${extra}</span>`;
  chips.push(chip(h.junk, "junk files",
    h.junk ? ` <button id="cleanjunk">Clean up</button>` : ""));
  chips.push(chip(h.lyrics_none, "tracks without lyrics"));
  chips.push(chip(h.missing_art, "tracks missing embedded art"));
  chips.push(chip(h.missing_cover.length, "albums missing cover.jpg"));
  chips.push(chip(h.number_gaps.length, "albums with numbering gaps"));
  if (h.tiny_files.length) chips.push(chip(h.tiny_files.length, "suspiciously small files"));
  $("health").innerHTML = `<div class="hlabel">Micro SD Card health</div>` + chips.join("");
  const cj = $("cleanjunk");
  if (cj) cj.onclick = async (e) => {
    e.stopPropagation();
    if (!await confirmModal("Remove junk files",
        `<p>${lib.health.junk} macOS/Windows junk files (._*, .DS_Store, Thumbs.db) will be permanently deleted from the Micro SD Card.</p>`)) return;
    const out = await api().clean_junk();
    out.error ? toast(out.error) : toast(`Removed ${out.files} junk files`, true);
    openLibrary();
  };
}

function renderArtists() {
  const box = $("libcontent");
  box.innerHTML = "";
  const grid = document.createElement("div");
  grid.className = "grid";
  lib.artists.filter(a => a.name.toLowerCase().includes(lib.filter)).forEach(a => {
    const d = document.createElement("div");
    d.className = "rel";
    d.innerHTML = `${a.art_rel ? `<img src="${libUrl(a.art_rel)}" loading="lazy" alt="">`
                              : `<div class="noart">♪</div>`}
      <div class="nm">${esc(a.name)}</div>
      <div class="tile-count">${a.albums} album${a.albums === 1 ? "" : "s"} · ${a.tracks} tracks</div>
      <div class="relbtns"><button data-act="ren">Rename</button><button data-act="del">Delete</button></div>`;
    d.onclick = async (e) => {
      if (e.target.dataset.act === "ren") return renameFolderUi(a.name, a.name, "artist");
      if (e.target.dataset.act === "del") return deleteUi([a.name], `artist “${a.name}”`);
      lib.artist = a.name;
      const out = await api().get_album(a.name);
      if (out.error) return toast(out.error);
      lib.albums = out.albums;
      lib.level = "albums";
      $("libsearch").value = ""; lib.filter = "";
      setLyrics(false);        // navigating closes the lyrics panel
      renderLibrary();
    };
    grid.appendChild(d);
  });
  box.appendChild(grid);
}

function renderAlbums() {
  const box = $("libcontent");
  box.innerHTML = "";
  const grid = document.createElement("div");
  grid.className = "grid";
  lib.albums.filter(a => a.name.toLowerCase().includes(lib.filter)).forEach(a => {
    const d = document.createElement("div");
    d.className = "rel";
    d.innerHTML = `${a.cover_rel ? `<img src="${libUrl(a.cover_rel)}" loading="lazy" alt="">`
                                 : `<div class="noart">♪</div>`}
      <div class="nm">${esc(a.name)}</div>
      <div class="tile-count">${a.tracks.length} tracks</div>
      <div class="relbtns"><button data-act="ren">Rename</button><button data-act="del">Delete</button></div>`;
    d.onclick = (e) => {
      const rel = `${lib.artist}/${a.name}`;
      if (e.target.dataset.act === "ren") return renameFolderUi(rel, a.name, "album");
      if (e.target.dataset.act === "del") return deleteUi([rel], `album “${a.name}”`);
      lib.album = a.name;
      lib.level = "tracks";
      $("libsearch").value = ""; lib.filter = "";
      setLyrics(false);        // navigating closes the lyrics panel
      renderLibrary();
    };
    grid.appendChild(d);
  });
  box.appendChild(grid);
}

function renderTracks() {
  const box = $("libcontent");
  const alb = lib.albums.find(a => a.name === lib.album);
  if (!alb) { lib.level = "albums"; return renderLibrary(); }
  box.innerHTML = "";
  const head = document.createElement("div");
  head.className = "tracks-head";
  head.innerHTML = `${alb.cover_rel ? `<img src="${libUrl(alb.cover_rel)}" alt="">` : ""}
    <div class="info"><h3>${esc(alb.name)}</h3>
    <div class="sub">${esc(lib.artist)} · ${alb.tracks.length} tracks</div></div>`;
  $("libhead").innerHTML = "";
  $("libhead").appendChild(head);   // header spans full width; panel top == table top
  const table = document.createElement("table");
  const tb = document.createElement("tbody");
  table.appendChild(tb);
  alb.tracks.filter(t => t.title.toLowerCase().includes(lib.filter)).forEach((t) => {
    const tr = document.createElement("tr");
    tr.dataset.rel = t.path;
    const lyr = t.lyrics === "synced" ? `<span class="badge good">♪ synced</span>`
              : t.lyrics === "plain" ? `<span class="badge warn">♪ plain</span>`
              : `<span class="badge">no lyrics</span>`;
    const artb = t.has_art ? "" : `<span class="badge warn">no art</span>`;
    tr.innerHTML = `
      <td class="num" data-num="${t.number || ""}">${t.number || ""}</td>
      <td class="t-title">${esc(t.title)}</td>
      <td class="badges">${lyr}${artb}</td>
      <td class="dur">${t.duration_s ? fmt(t.duration_s * 1000) : ""}</td>
      <td class="rowbtns"><button data-act="ren" title="Rename">✎</button>
        <button data-act="del" title="Delete">🗑</button></td>`;
    tr.onclick = (e) => {
      if (e.target.dataset.act === "ren") return renameTrackUi(t.path, t.title);
      if (e.target.dataset.act === "del") return deleteUi([t.path], `“${t.title}” (and its lyrics file)`);
      const queue = alb.tracks.map(x => x.path);
      playTrack(queue, queue.indexOf(t.path), alb);
    };
    tb.appendChild(tr);
  });
  box.appendChild(table);
  markPlayingRow();
}

/* ---------- player ---------- */
const ICON_PLAY = '<path fill="currentColor" d="M8 5v14l11-7z"/>';
const ICON_PAUSE = '<path fill="currentColor" d="M6 5h4v14H6zM14 5h4v14h-4z"/>';

function playTrack(queue, idx, alb, auto = false) {
  if (idx < 0 || idx >= queue.length) return;
  player.queue = queue;
  player.idx = idx;
  player.rel = queue[idx];
  const track = (alb || lib.albums.find(a => a.name === lib.album))
    ?.tracks.find(t => t.path === player.rel);
  player.meta = { title: track?.title || player.rel.split("/").pop().replace(/\.m4a$/i, ""),
                  artist: lib.artist || player.rel.split("/")[0],
                  art: alb?.cover_rel || player.meta?.art || null };
  audio.src = libUrl(player.rel);
  audio.play().catch(e => toast("Playback failed: " + e));
  $("pb-title").textContent = player.meta.title;
  $("pb-title").title = player.meta.title;
  $("pb-sub").textContent = player.meta.artist;
  $("pb-art").src = player.meta.art ? libUrl(player.meta.art) : "";
  updateSeekUi(0);
  const bar = $("playerbar");
  if (bar.classList.contains("hidden")) {
    bar.classList.remove("hidden");
    requestAnimationFrame(() => bar.classList.add("show"));
  }
  document.body.classList.add("has-player");
  loadLyrics(player.rel);
  if (!auto) setLyrics(true);       // row-click opens lyrics; auto-advance/prev/next keep state
  markPlayingRow();
}

function markPlayingRow() {
  document.querySelectorAll("#libcontent tr").forEach(tr => {
    const playing = !!player.rel && tr.dataset.rel === player.rel;
    tr.classList.toggle("playing", playing);
    const num = tr.querySelector(".num");
    if (!num || num.dataset.num === undefined) return;
    if (playing) num.innerHTML = `<span class="eq"><i></i><i></i><i></i></span>`;
    else num.textContent = num.dataset.num;
  });
}

function stopPlayback() {
  audio.pause();
  audio.removeAttribute("src");
  audio.load();
  player.rel = null;
  $("playerbar").classList.remove("show");
  $("playerbar").classList.add("hidden");
  document.body.classList.remove("has-player", "player-paused");
  setLyrics(false);
  markPlayingRow();
}

$("pb-play").onclick = () => audio.paused ? audio.play() : audio.pause();
$("pb-prev").onclick = () => playTrack(player.queue, player.idx - 1, undefined, true);
$("pb-next").onclick = () => playTrack(player.queue, player.idx + 1, undefined, true);
audio.addEventListener("play", () => {
  $("pb-play-svg").innerHTML = ICON_PAUSE;
  $("pb-play").classList.add("paused");
  document.body.classList.remove("player-paused");
});
audio.addEventListener("pause", () => {
  $("pb-play-svg").innerHTML = ICON_PLAY;
  $("pb-play").classList.remove("paused");
  document.body.classList.add("player-paused");
});
audio.addEventListener("ended", () => {
  if (player.idx + 1 < player.queue.length) playTrack(player.queue, player.idx + 1, undefined, true);
});
audio.addEventListener("error", () => {
  if (player.rel) toast("Playback error — was the Micro SD Card removed?");
});
audio.addEventListener("timeupdate", () => {
  if (!audio.duration) return;
  if (!scrubbing) updateSeekUi(audio.currentTime / audio.duration);
  $("pb-time").textContent = fmt(audio.currentTime * 1000);
  $("pb-dur").textContent = fmt(audio.duration * 1000);
  highlightLyric(audio.currentTime);
});

/* seek: full drag scrubbing with pointer capture */
let scrubbing = false;
function updateSeekUi(frac) {
  const pct = `${(Math.min(1, Math.max(0, frac)) * 100).toFixed(2)}%`;
  $("pb-seek-fill").style.width = pct;
  $("pb-thumb").style.left = pct;
}
function seekFromEvent(e) {
  const r = $("pb-seek").getBoundingClientRect();
  const frac = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
  if (audio.duration) audio.currentTime = frac * audio.duration;
  updateSeekUi(frac);
}
$("pb-seek").addEventListener("pointerdown", (e) => {
  if (!audio.duration) return;
  scrubbing = true;
  $("pb-seek").classList.add("scrubbing");
  $("pb-seek").setPointerCapture(e.pointerId);
  seekFromEvent(e);
});
$("pb-seek").addEventListener("pointermove", (e) => { if (scrubbing) seekFromEvent(e); });
$("pb-seek").addEventListener("pointerup", () => {
  scrubbing = false;
  $("pb-seek").classList.remove("scrubbing");
});

/* volume (persisted) */
{
  const saved = +(localStorage.getItem("hl-volume") ?? 100);
  audio.volume = saved / 100;
  $("pb-vol").value = saved;
  $("pb-vol").oninput = () => {
    audio.volume = +$("pb-vol").value / 100;
    localStorage.setItem("hl-volume", $("pb-vol").value);
  };
}
window.addEventListener("keydown", (e) => {
  if (["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
  if (!player.rel) return;
  if (e.code === "Space") { e.preventDefault(); $("pb-play").onclick(); }
  if (e.code === "ArrowLeft") audio.currentTime = Math.max(0, audio.currentTime - 10);
  if (e.code === "ArrowRight") audio.currentTime = Math.min(audio.duration || 0, audio.currentTime + 10);
});
window.addEventListener("py:stop_playback", (e) => {
  const paths = (e.detail.paths || []).map(p => p.replace(/\\/g, "/"));
  if (player.rel && (paths.length === 0 ||
      paths.some(p => player.rel === p || player.rel.startsWith(p + "/")))) {
    stopPlayback();
  }
});

/* ---------- lyrics panel (visibility owned by setLyrics) ---------- */
function setLyrics(open) {
  const inLibrary = !$("view-library").classList.contains("hidden");
  const show = !!(open && player.rel && inLibrary);
  $("lyrics").classList.toggle("hidden", !show);
  $("pb-lyrics").classList.toggle("active", show);
  player.lyricsOpen = show;
}
$("lyr-close").onclick = () => setLyrics(false);
$("pb-lyrics").onclick = () => {
  if (!player.rel) return;
  if ($("view-library").classList.contains("hidden")) setMode("library");
  setLyrics(!player.lyricsOpen);
};

async function loadLyrics(rel) {
  const out = await api().get_lyrics(rel);
  player.lyrics = out;
  player.line = -1;
  const body = $("lyr-body");
  $("lyr-title").textContent = !out.lines.length ? "Lyrics"
    : out.synced ? "Lyrics — synced" : "Lyrics — plain (not synced)";
  if (!out.lines.length) {
    body.innerHTML = `<div class="none">No lyrics file (.lrc) for this track.</div>`;
    return;
  }
  body.innerHTML = out.lines.map(([t, txt], i) =>
    `<div class="ln" data-i="${i}" data-t="${t}">${esc(txt) || "&nbsp;"}</div>`).join("");
  if (out.synced) body.querySelectorAll(".ln").forEach(ln =>
    ln.onclick = () => { audio.currentTime = +ln.dataset.t; audio.play(); });
}

function highlightLyric(t) {
  const L = player.lyrics;
  if (!L || !L.synced) return;
  let idx = -1;
  for (let i = 0; i < L.lines.length && L.lines[i][0] <= t; i++) idx = i;
  if (idx === player.line) return;
  player.line = idx;
  const body = $("lyr-body");
  body.querySelectorAll(".ln").forEach((ln, i) => ln.classList.toggle("now", i === idx));
  const now = body.querySelector(".ln.now");
  if (!now) return;
  // single page scroll: follow the current line only when it's already near
  // the viewport, so browsing elsewhere is never hijacked
  const r = now.getBoundingClientRect();
  if (r.top > -80 && r.top < window.innerHeight + 80) {
    window.scrollTo({ top: window.scrollY + r.top - window.innerHeight / 2,
                      behavior: "smooth" });
  }
}

/* ---------- modal + file ops ---------- */
function confirmModal(title, bodyHtml, okLabel = "Delete", cancelLabel = "Cancel") {
  return new Promise(resolve => {
    $("modal-title").textContent = title;
    $("modal-body").innerHTML = bodyHtml;
    $("modal-ok").textContent = okLabel;
    $("modal-ok").hidden = false;
    $("modal-cancel").textContent = cancelLabel;
    $("modal-cancel").hidden = (okLabel === "Close");   // nothing to cancel
    $("modal-wrap").classList.remove("hidden");
    const done = (v) => { $("modal-wrap").classList.add("hidden"); resolve(v); };
    $("modal-ok").onclick = () => done(true);
    $("modal-cancel").onclick = () => done(false);
  });
}

function inputModal(title, initial, okLabel = "Rename",
                    preview = (v) => `On Micro SD Card: ${fsSafe(v)}`, placeholder = "") {
  return new Promise(resolve => {
    $("modal-title").textContent = title;
    $("modal-body").innerHTML =
      `<input id="modal-input" type="text" spellcheck="false"><div class="preview" id="modal-preview"></div>`;
    $("modal-ok").textContent = okLabel;
    $("modal-cancel").textContent = "Cancel";
    $("modal-cancel").hidden = false;
    $("modal-wrap").classList.remove("hidden");
    const inp = $("modal-input");
    inp.value = initial;
    inp.placeholder = placeholder;
    const prev = () => $("modal-preview").textContent = preview ? preview(inp.value) : "";
    inp.oninput = prev; prev();
    inp.focus(); inp.select();
    const done = (v) => { $("modal-wrap").classList.add("hidden"); resolve(v); };
    $("modal-ok").onclick = () => done(inp.value.trim() || null);
    $("modal-cancel").onclick = () => done(null);
    inp.onkeydown = (e) => { if (e.key === "Enter") $("modal-ok").onclick(); };
  });
}

const mb = (n) => (n / 1e6).toFixed(1) + " MB";

async function deleteUi(rels, label) {
  const plan = await api().plan_delete(rels);
  if (plan.error) return toast(plan.error);
  const ok = await confirmModal(`Delete ${label}?`,
    `<p>${plan.files} file${plan.files === 1 ? "" : "s"} · ${mb(plan.bytes)}</p>
     <div class="danger-note">The Micro SD Card has no recycle bin — this is permanent.</div>`);
  if (!ok) return;
  const out = await api().delete_paths(rels);
  out.error ? toast(out.error) : toast(`Deleted ${out.files} files (${mb(out.bytes)})`, true);
  openLibrary();
  refreshCard();
}

async function renameTrackUi(rel, current) {
  const name = await inputModal("Rename track", current);
  if (!name || name === current) return;
  const out = await api().rename_track(rel, name);
  out.error ? toast(out.error) : toast("Renamed (file + lyrics + tag)", true);
  openLibrary();
}

async function renameFolderUi(rel, current, level) {
  const name = await inputModal(`Rename ${level}`, current);
  if (!name || name === current) return;
  const out = await api().rename_folder(rel, name, level);
  if (out.error) return toast(out.error);
  toast(`Renamed — ${out.retagged} file tag${out.retagged === 1 ? "" : "s"} updated`, true);
  if (level === "artist" && lib.artist === current) lib.artist = name;
  openLibrary();
  refreshCard();
}

/* mark job view active so mode switching returns to it (FR-B1.1) */
window.addEventListener("py:job_progress", () => { $("view-job").dataset.active = "1"; });
window.addEventListener("py:job_done", () => { $("view-job").dataset.active = "1"; });
// library auto-update after jobs is driven by py:library_refreshed (fires once
// the post-job rescan has actually finished — job_done arrives before that)

/* ---------- boot ---------- */
window.addEventListener("pywebviewready", async () => {
  await refreshCard();
  const { job } = await api().get_job();
  if (job) return rehydrateJob(job);     // reloaded mid-job (or before dismissing results)
  show("paste");
  $("linkbox").focus();
});
