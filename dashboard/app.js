let AUTO_TIMER = null;
let AUTO_ENABLED = true;
let SELECTED_BRAIN = { pipe: "yt", key: "central" };
let SNAPSHOT = {};

const TITLES = {
  overview: "Overview",
  brainmap: "Brain Map & Routing",
  agents: "Live Agents & Chat",
  research: "Deep Research Inspector",
  edits: "Video Edits & Live Views",
  history: "History & Brain Thoughts",
};

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c]));
}

async function fetchJson(path) {
  const res = await fetch(path + "?t=" + Date.now());
  if (!res.ok) throw new Error(path);
  return res.json();
}

function switchTab(tabId, btn) {
  document.querySelectorAll(".tab-panel").forEach(el => el.classList.remove("active"));
  document.querySelectorAll(".nav-item").forEach(el => el.classList.remove("active"));
  const panel = document.getElementById("tab-" + tabId);
  if (panel) panel.classList.add("active");
  if (btn) btn.classList.add("active");
  document.getElementById("page-title").textContent = TITLES[tabId] || "Overview";
}

function configureOwnerPin() {
  const cur = localStorage.getItem("owner_pin_code") || "";
  const entered = prompt(cur ? "Enter new Owner PIN (leave blank to remove lock):" : "Set an Owner PIN for this browser:");
  if (entered === null) return;
  if (!entered.trim()) {
    localStorage.removeItem("owner_pin_code");
    alert("Owner PIN lock removed.");
  } else {
    localStorage.setItem("owner_pin_code", entered.trim());
    alert("Owner PIN saved on this browser.");
  }
}

function checkPinGate() {
  const saved = localStorage.getItem("owner_pin_code");
  const isLocal = ["localhost", "127.0.0.1", ""].includes(location.hostname);
  if (saved && !isLocal && sessionStorage.getItem("owner_unlocked") !== "1") {
    document.getElementById("pin-modal").classList.remove("hidden");
  }
}

function unlockOwnerPin() {
  const val = document.getElementById("pin-input").value.trim();
  const saved = localStorage.getItem("owner_pin_code") || "";
  if (val === saved) {
    sessionStorage.setItem("owner_unlocked", "1");
    document.getElementById("pin-modal").classList.add("hidden");
    document.getElementById("pin-err").textContent = "";
  } else {
    document.getElementById("pin-err").textContent = "Incorrect Owner PIN.";
  }
}

function toggleAutoRefresh() {
  AUTO_ENABLED = !AUTO_ENABLED;
  document.getElementById("auto-btn").textContent = AUTO_ENABLED ? "Pause Auto (15s)" : "Resume Auto (15s)";
  document.getElementById("poll-label").textContent = AUTO_ENABLED ? "Live 15s" : "Paused";
}

function renderAgentCard(a) {
  const st = a.status || "idle";
  return `
    <div class="card">
      <div class="card-head">
        <strong><span class="dot dot-${esc(st)}"></span>${esc(a.name)}</strong>
        <span class="badge">${esc(st)}</span>
      </div>
      <div class="muted">${esc(a.role)}</div>
      <div style="margin-top:8px;font-size:13px;"><strong>Task:</strong> ${esc(a.last_task)}</div>
      <div style="margin-top:4px;font-size:12px;color:#cbd5e1;">${esc(a.message)}</div>
      <div class="muted" style="margin-top:6px;">Time: ${esc(a.time_taken_sec)}s · ${esc(a.updated_at)}</div>
    </div>`;
}

function renderStageBar(stage, qaPassed, published) {
  const s = String(stage || "").toLowerCase();
  const steps = [
    { label: "Research", done: true },
    { label: "Crew Script", done: s !== "scripting" && (s.includes("producing") || s.includes("render") || s.includes("qa") || s === "published"), now: s.includes("scripting") },
    { label: "Visual & Voice", done: s.includes("render") || s.includes("qa") || s === "published", now: s === "producing_assets" },
    { label: "FFmpeg Edit", done: s.includes("qa") || s === "published", now: s === "rendering" },
    { label: "QA Gate", done: qaPassed, now: s === "qa_checking" },
    { label: "Live YT", done: published, now: s === "qa_passed" && !published },
  ];
  return `<div class="stage-bar">${steps.map(st => `<span class="stage-step ${st.done ? "done" : st.now ? "now" : ""}">${esc(st.label)}</span>`).join("")}</div>`;
}

function inspectBrain(pipe, key, btn) {
  SELECTED_BRAIN = { pipe, key };
  document.querySelectorAll(".brain-node").forEach(el => el.classList.remove("active-node"));
  if (btn) btn.classList.add("active-node");

  const titleEl = document.getElementById("bi-title");
  const tagEl = document.getElementById("bi-tag");
  const bodyEl = document.getElementById("bi-body");

  if (pipe === "yt") {
    const b = SNAPSHOT.ytBrain || {};
    if (key === "central") {
      const cb = b.central_brain || {};
      titleEl.textContent = "YT Office Central Strategy Brain";
      tagEl.textContent = "data/brain.json";
      bodyEl.innerHTML = `
        <div><strong>Mission:</strong> ${esc(cb.mission || "-")}</div>
        <div style="margin-top:8px;"><strong>Winning Genres:</strong> ${esc((cb.winning_genres || []).join(", ") || "Discovering...")}</div>
        <div style="margin-top:4px;"><strong>Probation Genres:</strong> ${esc((cb.probation_genres || []).join(", ") || "None")}</div>
        <div style="margin-top:8px;"><strong>Monetization Guardrails:</strong></div>
        <ul>${(cb.monetization_guardrails || []).map(g => `<li>${esc(g)}</li>`).join("")}</ul>
        <div><strong>Rejected Topics (${(b.rejected_topics || []).length}):</strong> ${esc((b.rejected_topics || []).slice(0, 6).join(" | ") || "None")}</div>
      `;
    } else {
      const ab = (b.agent_brains || {})[key] || {};
      titleEl.textContent = `YT Agent Brain: ${key}`;
      tagEl.textContent = "agent_brain";
      bodyEl.innerHTML = `
        <div><strong>Focus:</strong> ${esc(ab.focus || "-")}</div>
        <div style="margin-top:8px;"><strong>Guardrails:</strong></div>
        <ul>${(ab.guardrails || []).map(g => `<li>${esc(g)}</li>`).join("")}</ul>
        <div><strong>Learned Rules:</strong></div>
        <ul>${(ab.learned_rules || []).length ? ab.learned_rules.map(r => `<li>${esc(r)}</li>`).join("") : "<li class='muted'>Collecting performance feedback...</li>"}</ul>
      `;
    }
  } else {
    const igb = SNAPSHOT.igBrain || {};
    if (key === "central") {
      const cs = igb.central_strategy_brain || {};
      titleEl.textContent = "Isolated Original IG Central Brain";
      tagEl.textContent = "ig_data/ig_brain.json";
      bodyEl.innerHTML = `
        <div><strong>Mission:</strong> ${esc(cs.mission || "-")}</div>
        <div style="margin-top:8px;"><strong>Topic Mode:</strong> ${esc(cs.topic_mode || "trend_first_all_topics")} | <strong>Active Skill:</strong> ${esc(cs.active_editing_skill)} | <strong>Target Dur:</strong> ${esc(cs.active_duration_target_sec)}s</div>
        <div style="margin-top:6px;"><strong>Hypothesis:</strong> ${esc(cs.active_hypothesis || "-")}</div>
      `;
    } else {
      const sec = igb[key] || {};
      titleEl.textContent = `IG Brain Module: ${key}`;
      tagEl.textContent = "ig_brain";
      bodyEl.innerHTML = `<pre style="white-space:pre-wrap;font-size:12px;color:#cbd5e1;margin:0;">${esc(JSON.stringify(sec, null, 2))}</pre>`;
    }
  }
}

async function loadAll() {
  try {
    const [state, board, schedule, history, brain, brief, perf, igBrain, igHist] = await Promise.all([
      fetchJson("../data/state.json"),
      fetchJson("../data/board.json"),
      fetchJson("../data/schedule.json"),
      fetchJson("../data/runs/index.json").catch(() => ({ days: [] })),
      fetchJson("../data/brain.json").catch(() => null),
      fetchJson("../data/trend_brief.json").catch(() => null),
      fetchJson("../data/performance.json").catch(() => ({ videos: [] })),
      fetchJson("../ig_data/ig_brain.json").catch(() => null),
      fetchJson("../ig_data/posted_history.json").catch(() => ({ posts: [] })),
    ]);

    SNAPSHOT = { ytBrain: brain, igBrain };

    document.getElementById("meta-line").textContent =
      `Updated: ${state.updated_at || "-"} | Date: ${schedule.date || "-"} | Mode: ${schedule.dry_run ? "DRY-RUN" : "LIVE 24/7"}`;

    const cnt24 = state.upload_counter_24h || { count: 0, limit: 4 };
    document.getElementById("kpi-24h").textContent = `${cnt24.count ?? 0} / ${cnt24.limit ?? 4}`;

    const slots = schedule.slots || [];
    const pubCount = slots.filter(s => s.published).length;
    document.getElementById("kpi-today").textContent = `${pubCount} / ${slots.length}`;

    const perfVids = perf.videos || [];
    const totalYtViews = perfVids.reduce((a, v) => a + Number(v.yt_views || 0), 0);
    const igPosts = (igHist.posts || []).filter(p => !p.dry_run);
    document.getElementById("kpi-views").textContent = totalYtViews.toLocaleString();
    document.getElementById("kpi-ig-sub").textContent = `IG Original: ${igPosts.length} reels published`;

    const igCs = (igBrain && igBrain.central_strategy_brain) || {};
    document.getElementById("kpi-ig-skill").textContent = igCs.active_editing_skill || "-";
    document.getElementById("kpi-ig-mode").textContent = `${igCs.topic_mode || "trend_first_all_topics"} · ${igCs.daily_reel_target || 2}/day`;

    const lrr = state.last_real_run || { time: state.updated_at || "-", videos_made: 0, published: 0, dry_run: true, summary: "" };
    const lrrBox = document.getElementById("last-run-box");
    const lrrBadge = document.getElementById("lrr-badge");
    const madeZero = Number(lrr.videos_made || 0) === 0 && Number(lrr.published || 0) === 0;
    lrrBox.className = `card last-run-box ${madeZero ? "last-run-zero" : "last-run-ok"}`;
    lrrBadge.className = `badge ${madeZero ? "badge-fail" : "badge-pass"}`;
    lrrBadge.textContent = madeZero ? "IDLE / CAP" : `${lrr.videos_made} MADE · ${lrr.published} LIVE`;
    document.getElementById("lrr-body").innerHTML =
      `Time: <strong>${esc(lrr.time)}</strong> &nbsp;|&nbsp; ${esc(lrr.summary || "-")}`;

    document.getElementById("alerts-box").innerHTML = (state.alerts || []).map(al => `
      <div class="alert-${al.level === "red" ? "red" : "yellow"}">
        <strong>${esc(al.title)}</strong> (${esc(al.timestamp)})<br><span>Fix: ${esc(al.fix)}</span>
      </div>`).join("");

    // Thoughts preview & full thoughts
    const ytThoughts = (brain && brain.thinking_log) || [];
    const igThoughts = (igBrain && igBrain.thinking_log) || [];
    const combinedThoughts = [
      ...ytThoughts.map(t => ({ ...t, src: "YT Brain" })),
      ...igThoughts.map(t => ({ ...t, src: "IG Brain" })),
    ].sort((a, b) => String(b.timestamp || "").localeCompare(String(a.timestamp || "")));

    const thoughtHtml = list => list.length ? list.map(t => `
      <div class="sub-row">
        <span class="badge">${esc(t.src)}</span> <span class="badge badge-warn">${esc(t.trigger)}</span>
        <span class="muted">${esc(t.timestamp)}</span>
        <div style="margin-top:4px;"><strong>Diagnosis:</strong> ${esc(t.diagnosis)}</div>
        <div class="muted" style="margin-top:2px;"><strong>Action:</strong> ${esc(t.action_taken)}</div>
      </div>`).join("") : `<div class="muted">No brain thoughts logged yet.</div>`;
    document.getElementById("overview-thoughts").innerHTML = thoughtHtml(combinedThoughts.slice(0, 4));
    document.getElementById("thoughts-full").innerHTML = thoughtHtml(combinedThoughts.slice(0, 20));

    // Overview active stages
    document.getElementById("overview-stages").innerHTML = slots.length ? slots.map(s => `
      <div class="sub-row">
        <strong>#${esc(s.slot_index)} (${esc(s.slot_time)} IST)</strong> — ${esc(s.title || s.topic)}
        ${renderStageBar(s.stage, s.qa_passed, s.published)}
      </div>`).join("") : `<div class="muted">No slots queued yet.</div>`;

    // Brain Map Nodes
    const ytAgents = Object.keys((brain && brain.agent_brains) || {});
    document.getElementById("yt-brain-nodes").innerHTML = ytAgents.map(k => `
      <button class="brain-node" onclick="inspectBrain('yt','${esc(k)}', this)">
        <span class="node-tag">AGENT BRAIN</span>
        <strong>${esc(k)}</strong>
        <small>${esc(((brain.agent_brains[k] || {}).focus || "").slice(0, 48))}</small>
      </button>`).join("");

    const igModules = ["trend_brain", "topic_brain", "editor_brain", "hashtag_brain"];
    document.getElementById("ig-brain-nodes").innerHTML = igModules.map(k => `
      <button class="brain-node" onclick="inspectBrain('ig','${esc(k)}', this)">
        <span class="node-tag">IG MODULE</span>
        <strong>${esc(k)}</strong>
        <small>Click to inspect state</small>
      </button>`).join("");
    inspectBrain(SELECTED_BRAIN.pipe, SELECTED_BRAIN.key, null);

    // Live Agents & Board Chat
    const agents = state.agents || {};
    document.getElementById("manager-slot").innerHTML = agents.manager ? renderAgentCard(agents.manager) : "";
    const employees = Object.values(agents).filter(a => a.id !== "manager");
    document.getElementById("employees-grid").innerHTML = employees.map(renderAgentCard).join("");

    const msgs = (board.messages || []).slice().reverse();
    document.getElementById("board-feed").innerHTML = msgs.length ? msgs.map(m => `
      <div class="chat-item">
        <strong style="color:#38bdf8">${esc(m.sender)}</strong> &rarr; <strong style="color:#a78bfa">${esc(m.receiver)}</strong>
        <span class="badge">${esc(m.type)}</span> ${m.video_id ? `<span class="muted">[${esc(m.video_id)}]</span>` : ""}
        <div style="margin-top:3px;">${esc(m.text)}</div>
        <div class="muted">${esc(m.timestamp)}</div>
      </div>`).join("") : `<div class="muted">No board messages yet.</div>`;

    // Research Inspector
    const tel = (brief && brief.research_telemetry) || {};
    document.getElementById("res-provider").textContent = (brief && brief.provider) || "-";
    const sb = tel.sources_breakdown || {};
    document.getElementById("res-sources").innerHTML = Object.keys(sb).length
      ? Object.entries(sb).map(([k, v]) => `<span class="pill">${esc(k)}: <strong>${esc(v)}</strong></span>`).join("")
      : `<span class="muted">Run once to populate live research telemetry.</span>`;
    document.getElementById("res-rejected").innerHTML =
      `<strong>Blocked / Rejected Duplicates:</strong> ${esc((tel.rejected_duplicates || []).join(" | ") || "None")}`;
    document.getElementById("res-selected").innerHTML = (brief && brief.topics || []).map((t, i) => `
      <div class="sub-row">
        <strong>#${i + 1} [${esc(t.genre)}]</strong> ${esc(t.topic)}
        <div class="muted" style="margin-top:3px;">Hook Style: ${esc(t.hook_style || "-")} · Reason: ${esc(t.reason || "-")}</div>
        <div class="muted" style="margin-top:2px;">Live signal: ${esc(t.trend_source || "-")} · ${t.trend_url ? `<a href="${esc(t.trend_url)}" target="_blank">${esc(t.trend_signal_title || "source")}</a>` : esc(t.trend_signal_title || "-")}</div>
      </div>`).join("") || `<div class="muted">No research brief yet.</div>`;
    document.getElementById("res-signals").innerHTML = (tel.sample_signals || []).map(s => `
      <div class="sub-row"><span class="badge">${esc(s.source)}</span> ${esc(s.title)}</div>`).join("") || `<div class="muted">No raw signals logged yet.</div>`;

    // Edits & Live Views
    const perfByVid = Object.fromEntries(perfVids.map(v => [v.video_id, v]));
    document.getElementById("videos-list").innerHTML = slots.length ? slots.map(v => {
      const pv = perfByVid[v.video_id] || {};
      const previews = (v.scenes_preview || []).map((sp, i) => `<span class="pill">S${i + 1}: ${esc(sp.caption)} (${esc(sp.visual.slice(0, 22))})</span>`).join("");
      return `
        <div class="card">
          <div class="card-head">
            <strong>#${esc(v.slot_index)} (${esc(v.slot_time)} IST) — ${esc(v.title || v.topic)}</strong>
            <span class="badge ${v.qa_passed ? "badge-pass" : "badge-fail"}">${v.qa_passed ? "QA PASS" : "PENDING/FAIL"}</span>
          </div>
          <div class="muted">Genre: <strong>${esc(v.genre || "-")}</strong> · Views: <strong>${esc(pv.yt_views ?? 0)}</strong> · Likes: <strong>${esc(pv.yt_likes ?? 0)}</strong></div>
          ${renderStageBar(v.stage, v.qa_passed, v.published)}
          ${previews ? `<div class="pill-row" style="margin-top:8px;">${previews}</div>` : ""}
          ${v.qa_reasons && v.qa_reasons.length ? `<div style="color:#fca5a5;font-size:12px;margin-top:6px;">QA Notes: ${esc(v.qa_reasons.join("; "))}</div>` : ""}
          <div style="margin-top:8px;font-size:12px;">YouTube: ${v.youtube_url ? `<a href="${esc(v.youtube_url)}" target="_blank">${esc(v.youtube_url)}</a>` : "Waiting slot / rendering"}</div>
        </div>`;
    }).join("") : `<div class="card muted">No videos planned yet.</div>`;

    document.getElementById("ig-list").innerHTML = igPosts.length ? igPosts.slice().reverse().slice(0, 10).map(p => `
      <div class="card">
        <div class="card-head">
          <strong>${esc(p.topic || p.clip_id)}</strong>
          <span class="badge badge-pass">${esc(p.category || p.niche || "trending")} · ${esc(p.edit_skill || "-")}</span>
        </div>
        <div class="muted" style="margin-top:4px;">Plays: <strong>${esc(p.ig_plays ?? 0)}</strong> · Saves: <strong>${esc(p.ig_saved ?? 0)}</strong> · Likes: <strong>${esc(p.ig_likes ?? 0)}</strong> · ${esc(p.published_at || p.date)}</div>
        <div style="margin-top:6px;font-size:12px;">${p.instagram_url ? `<a href="${esc(p.instagram_url)}" target="_blank">${esc(p.instagram_url)}</a>` : "Posted"}</div>
      </div>`).join("") : `<div class="card muted">No live Original IG Reels published yet.</div>`;

    // History table
    const days = history.days || [];
    document.getElementById("history-body").innerHTML = days.length ? days.map(d => `
      <tr>
        <td>${esc(d.date)}</td>
        <td>${esc(d.planned)}</td>
        <td>${esc(d.qa_passed)}</td>
        <td>${esc(d.published)}</td>
        <td>${d.dry_run ? "Dry-Run" : "Live"}</td>
        <td>${esc(d.summary)}</td>
      </tr>`).join("") : `<tr><td colspan="6" class="muted">No run history yet.</td></tr>`;
  } catch (e) {
    document.getElementById("meta-line").textContent = "Serve via local HTTP server or GitHub Pages to view live JSON telemetry.";
  }
}

checkPinGate();
loadAll();
AUTO_TIMER = setInterval(() => { if (AUTO_ENABLED) loadAll(); }, 15000);
