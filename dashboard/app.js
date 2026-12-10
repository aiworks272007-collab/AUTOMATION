function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c]));
}

async function fetchJson(path) {
  const res = await fetch(path + "?t=" + Date.now());
  if (!res.ok) throw new Error(path);
  return res.json();
}

function renderAgentCard(a) {
  const st = a.status || "idle";
  return `
    <div class="card">
      <div class="agent-head">
        <strong><span class="dot dot-${esc(st)}"></span>${esc(a.name)}</strong>
        <span class="badge">${esc(st)}</span>
      </div>
      <div class="muted">${esc(a.role)}</div>
      <div style="margin-top:8px;font-size:13px;"><strong>Task:</strong> ${esc(a.last_task)}</div>
      <div style="margin-top:4px;font-size:12px;color:#cbd5e1;">${esc(a.message)}</div>
      <div class="muted" style="margin-top:6px;">Time: ${esc(a.time_taken_sec)}s · ${esc(a.updated_at)}</div>
    </div>`;
}

async function loadAll() {
  try {
    const [state, board, schedule, history, brain] = await Promise.all([
      fetchJson("../data/state.json"),
      fetchJson("../data/board.json"),
      fetchJson("../data/schedule.json"),
      fetchJson("../data/runs/index.json").catch(() => ({ days: [] })),
      fetchJson("../data/brain.json").catch(() => null)
    ]);

    document.getElementById("meta-line").textContent =
      `Last update: ${state.updated_at} | Schedule date: ${schedule.date || "-"} | Mode: ${schedule.dry_run ? "DRY-RUN" : "LIVE"}`;

    const lrr = state.last_real_run || { time: state.updated_at || "-", videos_made: 0, published: 0, dry_run: true };
    const lrrBox = document.getElementById("last-run-box");
    const lrrBadge = document.getElementById("lrr-badge");
    const madeZero = Number(lrr.videos_made || 0) === 0;
    lrrBox.className = `card last-run-box ${madeZero ? "last-run-zero" : "last-run-ok"}`;
    lrrBadge.className = `badge ${madeZero ? "badge-fail" : "badge-pass"}`;
    lrrBadge.textContent = madeZero ? "0 VIDEOS MADE" : `${lrr.videos_made} MADE`;
    document.getElementById("lrr-body").innerHTML =
      `Time: <strong>${esc(lrr.time)}</strong> &nbsp;|&nbsp; Videos made: <strong>${esc(lrr.videos_made)}</strong> &nbsp;|&nbsp; Published: <strong>${esc(lrr.published)}</strong> (${lrr.dry_run ? "dry_run on" : "live"})`;

    const cnt24 = state.upload_counter_24h || { count: 0, limit: 4 };
    const el24 = document.getElementById("stat-24h");
    if (el24) el24.textContent = `${cnt24.count ?? 0} / ${cnt24.limit ?? 4} (24/7)`;

    const alerts = state.alerts || [];
    document.getElementById("alerts-box").innerHTML = alerts.map(al => `
      <div class="alert-${al.level === "red" ? "red" : "yellow"}">
        <strong>${esc(al.title)}</strong> (${esc(al.timestamp)})<br>
        <span>Fix: ${esc(al.fix)}</span>
      </div>`).join("");

    const agents = state.agents || {};
    document.getElementById("manager-slot").innerHTML = agents.manager ? renderAgentCard(agents.manager) : "";
    const employees = Object.values(agents).filter(a => a.id !== "manager");
    document.getElementById("employees-grid").innerHTML = employees.map(renderAgentCard).join("");

    const brainEl = document.getElementById("brain-panel");
    if (brain && brain.central_brain) {
      const guardrails = (brain.central_brain.monetization_guardrails || []).map(g => `<li>${esc(g)}</li>`).join("");
      const decs = (brain.recent_decisions || []).slice(0, 8).map(d => `
        <div style="margin-top:4px;font-size:12px;">
          <span class="badge ${d.status === "approved" ? "badge-pass" : "badge-fail"}">${esc(d.status.toUpperCase())}</span>
          <strong>${esc(d.agent)}</strong>: ${esc(d.topic)} <span class="muted">(${esc(d.reason)})</span>
        </div>`).join("");
      brainEl.innerHTML = `
        <div><strong>Central Brain:</strong> ${esc(brain.central_brain.mission || "")}</div>
        <ul style="margin:8px 0 8px 18px;font-size:13px;color:#cbd5e1;">${guardrails}</ul>
        <div style="margin-top:8px;"><strong>Recent Brain Decisions (Approvals / Rejections):</strong></div>
        ${decs || '<div class="muted" style="margin-top:4px;">No brain decisions logged yet.</div>'}
      `;
    } else {
      brainEl.innerHTML = `<div class="muted">Brain initializing on next run...</div>`;
    }

    const slots = schedule.slots || [];
    const pubCount = slots.filter(s => s.published).length;
    document.getElementById("stat-today").textContent = `${pubCount} / ${slots.length}`;
    document.getElementById("videos-list").innerHTML = slots.length ? slots.map(v => `
      <div class="card">
        <div class="agent-head">
          <strong>#${esc(v.slot_index)} (${esc(v.slot_time)} IST) — ${esc(v.title || v.topic)}</strong>
          <span class="badge ${v.qa_passed ? "badge-pass" : "badge-fail"}">${v.qa_passed ? "QA PASS" : "QA PENDING/FAIL"}</span>
        </div>
        <div class="muted">Genre: <strong>${esc(v.genre || "Dynamic")}</strong> · Character: <strong>${esc(v.character_name || "-")}</strong> · Topic: ${esc(v.topic)}</div>
        ${v.qa_reasons && v.qa_reasons.length ? `<div style="color:#fca5a5;font-size:12px;margin-top:6px;">QA Notes: ${esc(v.qa_reasons.join("; "))}</div>` : ""}
        <div style="margin-top:8px;font-size:12px;">
          YouTube: ${v.youtube_url ? `<a href="${esc(v.youtube_url)}" target="_blank">${esc(v.youtube_url)}</a>` : "Pending"}<br>
          Instagram: ${v.instagram_url ? `<a href="${esc(v.instagram_url)}" target="_blank">${esc(v.instagram_url)}</a>` : "Pending"}
        </div>
      </div>`).join("") : `<div class="card muted">No videos scheduled yet today.</div>`;

    const msgs = (board.messages || []).slice().reverse();
    document.getElementById("board-feed").innerHTML = msgs.length ? msgs.map(m => `
      <div class="chat-item">
        <strong style="color:#38bdf8">${esc(m.sender)}</strong> &rarr; <strong style="color:#a78bfa">${esc(m.receiver)}</strong>
        <span class="badge">${esc(m.type)}</span> ${m.video_id ? `<span class="muted">[${esc(m.video_id)}]</span>` : ""}
        <div style="margin-top:3px;">${esc(m.text)}</div>
        <div class="muted">${esc(m.timestamp)}</div>
      </div>`).join("") : `<div class="muted">No team messages yet.</div>`;

    const days = history.days || [];
    const totalPlanned = days.reduce((s, d) => s + (d.planned || 0), 0);
    const totalPassed = days.reduce((s, d) => s + (d.qa_passed || 0), 0);
    document.getElementById("stat-rate").textContent = totalPlanned ? `${Math.round((totalPassed / totalPlanned) * 100)}%` : "-";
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
    document.getElementById("meta-line").textContent = "Run the office workflow once to populate data JSON files.";
  }
}

loadAll();
setInterval(loadAll, 30000);
