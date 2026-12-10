const state = {
  token: localStorage.getItem("findora_token") || "",
  user: null,
  categories: ["Electronics", "ID Cards", "Wallets", "Books", "Accessories", "Clothing", "Others"],
  authMode: "login",
  matches: [],
};

async function api(path, options = {}) {
  const headers = options.headers || {};
  if (state.token) {
    headers["Authorization"] = `Bearer ${state.token}`;
  }
  if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(path, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || "Request failed");
  }
  return data;
}

function showToast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  setTimeout(() => t.classList.add("hidden"), 3600);
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : d.toLocaleString();
}

function populateCategories() {
  const filterCat = document.getElementById("filter-category");
  filterCat.innerHTML = `<option value="">All Categories</option>` +
    state.categories.map(c => `<option value="${c}">${c}</option>`).join("");
  document.querySelectorAll(".category-select").forEach(sel => {
    sel.innerHTML = state.categories.map(c => `<option value="${c}">${c}</option>`).join("");
  });
}

function navigate(tab) {
  document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
  document.querySelectorAll(".nav-btn").forEach(b => b.classList.remove("active"));
  const panel = document.getElementById(`tab-${tab}`);
  const btn = document.querySelector(`.nav-btn[data-tab="${tab}"]`);
  if (panel) panel.classList.add("active");
  if (btn) btn.classList.add("active");

  if (tab === "feed") loadItems();
  if (tab === "matches") loadMatches();
  if (tab === "my-reports") loadMyReports();
  if (tab === "admin") loadAdminOverview();
}

async function init() {
  populateCategories();
  // Set default datetime-local values to now
  const nowLocal = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  document.querySelectorAll('input[type="datetime-local"]').forEach(inp => { inp.value = nowLocal; });

  if (state.token) {
    try {
      const data = await api("/api/auth/me");
      state.user = data.user;
    } catch {
      state.token = "";
      localStorage.removeItem("findora_token");
    }
  }
  renderAuthArea();
  await Promise.all([loadStats(), loadItems()]);
  if (state.user) {
    loadMatches();
    loadNotifications();
  }
}

function renderAuthArea() {
  const area = document.getElementById("auth-area");
  const notifWrap = document.getElementById("notif-wrapper");
  const adminBtn = document.getElementById("admin-nav-btn");

  if (state.user) {
    notifWrap.classList.remove("hidden");
    adminBtn.classList.toggle("hidden", state.user.role !== "admin");
    area.innerHTML = `
      <span style="font-size:0.84rem;color:var(--text-muted);margin-right:8px;">
        ${escapeHtml(state.user.name)} <strong style="color:var(--emerald)">(${state.user.role})</strong>
      </span>
      <button class="btn btn-secondary btn-sm" onclick="logout()">Sign Out</button>
    `;
    document.getElementById("prof-name").value = state.user.name || "";
    document.getElementById("prof-email").value = state.user.email || "";
    document.getElementById("prof-contact").value = state.user.contact_info || "";
  } else {
    notifWrap.classList.add("hidden");
    adminBtn.classList.add("hidden");
    area.innerHTML = `<button class="btn btn-primary btn-sm" onclick="openAuthModal('login')">Sign In</button>`;
  }
}

function logout() {
  state.token = "";
  state.user = null;
  localStorage.removeItem("findora_token");
  renderAuthArea();
  loadItems();
  navigate("feed");
  showToast("Signed out.");
}

async function loadStats() {
  const s = await api("/api/stats");
  document.getElementById("stat-lost").textContent = s.total_lost;
  document.getElementById("stat-found").textContent = s.total_found;
  document.getElementById("stat-strong").textContent = s.strong_matches;
  document.getElementById("stat-recovered").textContent = s.recovered;
}

async function loadItems() {
  const q = document.getElementById("filter-q").value;
  const type = document.getElementById("filter-type").value;
  const cat = document.getElementById("filter-category").value;
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (type) params.set("report_type", type);
  if (cat) params.set("category", cat);

  const data = await api(`/api/items?${params.toString()}`);
  const grid = document.getElementById("items-grid");
  if (!data.items.length) {
    grid.innerHTML = `<p class="subtitle">No matching items found.</p>`;
    return;
  }
  grid.innerHTML = data.items.map(item => renderItemCard(item, false)).join("");
}

function renderItemCard(item, showManage) {
  const typeBadge = item.report_type === "lost"
    ? `<span class="badge badge-lost">Lost</span>`
    : `<span class="badge badge-found">Found</span>`;
  const privacyBadge = item.privacy_redacted && item.has_private_details
    ? `<span class="badge badge-privacy" title="Sensitive details hidden">Privacy Protected</span>`
    : "";

  const manageBtns = showManage
    ? `<div style="display:flex;gap:6px;margin-top:8px;">
         ${item.status !== "closed" ? `<button class="btn btn-xs btn-secondary" onclick="updateItemStatus(${item.id}, 'closed')">Close</button>` : `<button class="btn btn-xs btn-secondary" onclick="updateItemStatus(${item.id}, 'active')">Reopen</button>`}
         <button class="btn btn-xs btn-danger" onclick="deleteItem(${item.id})">Delete</button>
       </div>`
    : "";

  return `
    <article class="item-card">
      <div class="item-thumb">
        ${item.image_url ? `<img src="${item.image_url}" alt="${escapeHtml(item.item_name)}" />` : `<span class="no-img">No Image Uploaded</span>`}
      </div>
      <div class="item-body">
        <div class="item-meta">
          <div>${typeBadge} <span class="badge badge-cat">${escapeHtml(item.category)}</span></div>
          ${privacyBadge}
        </div>
        <h3 class="item-title">${escapeHtml(item.item_name)}</h3>
        <p class="item-desc">${escapeHtml(item.description)}</p>
        <div class="item-details">
          <span><strong>Location:</strong> ${escapeHtml(item.location)}</span>
          <span><strong>Time:</strong> ${formatDate(item.event_time)}</span>
          <span><strong>Traits:</strong> ${escapeHtml(item.distinctive_characteristics || "—")}</span>
          <span><strong>Status:</strong> ${escapeHtml(item.status.toUpperCase())}</span>
        </div>
        ${manageBtns}
      </div>
    </article>
  `;
}

async function submitItemForm(e, reportType) {
  e.preventDefault();
  if (!state.user) {
    openAuthModal("login");
    showToast("Please sign in to submit a report.");
    return;
  }
  const form = e.target;
  const fd = new FormData(form);
  fd.set("report_type", reportType);
  try {
    const res = await api("/api/items", { method: "POST", body: fd });
    form.reset();
    showToast(`Report submitted! AI Agent detected ${res.matches_detected} candidate match(es).`);
    await Promise.all([loadStats(), loadItems(), loadMatches(), loadNotifications()]);
    navigate("matches");
  } catch (err) {
    showToast(err.message);
  }
}

async function loadMatches() {
  const container = document.getElementById("matches-container");
  const logsContainer = document.getElementById("agent-logs-list");
  if (!state.user) {
    container.innerHTML = `<div class="card"><p class="subtitle">Sign in (or use a Quick Demo Login) to view AI matches, verify ownership, and coordinate item recovery.</p></div>`;
    logsContainer.innerHTML = "";
    return;
  }
  const [mData, lData] = await Promise.all([api("/api/matches"), api("/api/agent-logs")]);
  state.matches = mData.matches;

  const badge = document.getElementById("nav-match-count");
  badge.textContent = mData.matches.length;
  badge.classList.toggle("hidden", mData.matches.length === 0);

  if (!mData.matches.length) {
    container.innerHTML = `<div class="card"><p class="subtitle">No matches detected for your reports yet. Submit a report or click Re-Run AI Scan.</p></div>`;
  } else {
    container.innerHTML = mData.matches.map(renderMatchCard).join("");
  }

  logsContainer.innerHTML = lData.logs.length
    ? lData.logs.map(l => `
        <div class="log-row">
          <div>
            <strong style="color:var(--primary-hover)">[${escapeHtml(l.actor)}]</strong>
            <span style="margin-left:6px;">${escapeHtml(l.summary)}</span>
          </div>
          <span style="color:var(--text-muted);font-size:0.76rem;">${formatDate(l.created_at)}</span>
        </div>
      `).join("")
    : `<p class="subtitle">No agent activity logged yet.</p>`;
}

function renderMatchCard(m) {
  const clsBadge = m.classification === "Strong Match"
    ? "badge-strong"
    : m.classification === "Potential Match" ? "badge-potential" : "badge-low";

  const breakdownHtml = Object.entries(m.score_breakdown).map(([key, sig]) => {
    const scoreText = sig.available ? `${sig.score}%` : "N/A (Normalized)";
    const width = sig.available ? sig.score : 0;
    return `
      <div class="signal-box">
        <div class="signal-top">
          <strong style="text-transform:capitalize;">${key} (${sig.effective_weight_pct}%)</strong>
          <span>${scoreText}</span>
        </div>
        <div class="bar-track"><div class="bar-fill" style="width:${width}%"></div></div>
        <div class="signal-reason">${escapeHtml(sig.reason)}</div>
      </div>
    `;
  }).join("");

  const isLostOwner = state.user && m.lost_item && state.user.id === m.lost_item.user_id;
  const isFinder = state.user && m.found_item && state.user.id === m.found_item.user_id;
  const isAdmin = state.user && state.user.role === "admin";

  let actionBtns = "";
  if (m.status === "pending" && (isLostOwner || isAdmin)) {
    actionBtns += `<button class="btn btn-primary btn-sm" onclick="startVerification(${m.id})">Verify Ownership</button>`;
  }
  if (m.status === "verification_requested" && (isLostOwner || isAdmin)) {
    actionBtns += `<button class="btn btn-primary btn-sm" onclick="openVerificationModal(${m.id})">Answer Verification Questions</button>`;
  }
  if (m.status === "verification_requested" && (isFinder || isAdmin)) {
    actionBtns += `<button class="btn btn-success btn-sm" onclick="approveMatch(${m.id})">Approve Claim</button>`;
  }
  if (m.status === "verified") {
    actionBtns += `<button class="btn btn-primary btn-sm" onclick="openHandoverModal(${m.id})">Schedule Handover</button>`;
  }
  if (m.status === "handover_scheduled") {
    actionBtns += `<span class="badge badge-cat">Pickup Code: ${escapeHtml(m.handover_details.pickup_code || "")}</span>`;
    actionBtns += `<button class="btn btn-success btn-sm" onclick="confirmRecovery(${m.id})">Confirm Recovery</button>`;
  }
  if (m.status !== "recovered" && m.status !== "rejected") {
    actionBtns += `<button class="btn btn-danger btn-sm" onclick="rejectMatch(${m.id})">Dismiss</button>`;
  }

  return `
    <div class="match-card">
      <div class="match-header">
        <div>
          <span class="badge ${clsBadge}">${escapeHtml(m.classification)}</span>
          <span class="badge badge-cat" style="margin-left:6px;">Stage: ${escapeHtml(m.status.replace(/_/g, " "))}</span>
          ${m.verification_score !== null ? `<span class="badge badge-found" style="margin-left:6px;">Verification: ${m.verification_score}%</span>` : ""}
        </div>
        <div class="score-pill">${m.total_score}% Match</div>
      </div>

      <div class="match-pair">
        <div class="pair-box">
          ${m.lost_item?.image_url ? `<img src="${m.lost_item.image_url}" alt="Lost" />` : ""}
          <div>
            <span class="badge badge-lost">Lost #${m.lost_item_id}</span>
            <h4>${escapeHtml(m.lost_item?.item_name)}</h4>
            <p class="subtitle">${escapeHtml(m.lost_item?.location)} • ${formatDate(m.lost_item?.event_time)}</p>
          </div>
        </div>
        <div class="pair-box">
          ${m.found_item?.image_url ? `<img src="${m.found_item.image_url}" alt="Found" />` : ""}
          <div>
            <span class="badge badge-found">Found #${m.found_item_id}</span>
            <h4>${escapeHtml(m.found_item?.item_name)}</h4>
            <p class="subtitle">${escapeHtml(m.found_item?.location)} • ${formatDate(m.found_item?.event_time)}</p>
          </div>
        </div>
      </div>

      <div class="signals-grid">${breakdownHtml}</div>

      <div class="explanation-box">
        <strong>Why FINDORA matched these:</strong>
        ${escapeHtml((m.explanation.reasons || []).join(" • "))}
      </div>

      <div class="match-actions">${actionBtns}</div>
    </div>
  `;
}

async function triggerScan() {
  if (!state.user) return openAuthModal("login");
  const res = await api("/api/matches/scan", { method: "POST" });
  showToast(`AI Scan completed across ${res.scanned_items} active items.`);
  loadMatches();
  loadStats();
}

async function startVerification(matchId) {
  await api(`/api/matches/${matchId}/verify/start`, { method: "POST" });
  await loadMatches();
  openVerificationModal(matchId);
}

function openVerificationModal(matchId) {
  const m = state.matches.find(x => x.id === matchId);
  if (!m) return;
  document.getElementById("action-modal-title").textContent = `Ownership Verification — Match #${matchId}`;
  const qs = m.verification_questions || [];
  document.getElementById("action-modal-body").innerHTML = `
    <p class="subtitle" style="margin-bottom:12px;">Answer the AI Agent's questions to prove ownership without exposing sensitive public data.</p>
    <form onsubmit="submitVerification(event, ${matchId})">
      ${qs.map(q => `
        <div class="field">
          <label>${escapeHtml(q.question)}</label>
          <input type="text" class="input verif-ans" data-qid="${escapeHtml(q.id)}" required placeholder="Your answer..." />
        </div>
      `).join("")}
      <button type="submit" class="btn btn-primary full-width">Submit Answers to Agent</button>
    </form>
  `;
  document.getElementById("action-modal").classList.remove("hidden");
}

async function submitVerification(e, matchId) {
  e.preventDefault();
  const answers = Array.from(document.querySelectorAll(".verif-ans")).map(inp => ({
    id: inp.dataset.qid,
    answer: inp.value,
  }));
  const res = await api(`/api/matches/${matchId}/verify/submit`, {
    method: "POST",
    body: JSON.stringify({ answers }),
  });
  closeActionModal();
  showToast(res.auto_verified
    ? `Ownership verified (${res.verification_score}%)! You can now schedule handover.`
    : `Verification score ${res.verification_score}%. Queued for finder/admin review.`);
  loadMatches();
  loadNotifications();
}

async function approveMatch(matchId) {
  await api(`/api/matches/${matchId}/approve`, { method: "POST" });
  showToast("Claim approved!");
  loadMatches();
}

async function rejectMatch(matchId) {
  await api(`/api/matches/${matchId}/reject`, { method: "POST" });
  showToast("Match dismissed.");
  loadMatches();
}

function openHandoverModal(matchId) {
  document.getElementById("action-modal-title").textContent = `Schedule Safe Handover — Match #${matchId}`;
  document.getElementById("action-modal-body").innerHTML = `
    <form onsubmit="submitHandover(event, ${matchId})">
      <div class="field">
        <label>Pickup Location *</label>
        <input type="text" id="ho-loc" class="input" required value="Campus Security & Lost-and-Found Desk" />
      </div>
      <div class="field">
        <label>Proposed Time *</label>
        <input type="text" id="ho-time" class="input" required placeholder="e.g., Today at 4:30 PM" />
      </div>
      <div class="field">
        <label>Coordination Notes</label>
        <input type="text" id="ho-notes" class="input" placeholder="Bring student ID for pickup" />
      </div>
      <button type="submit" class="btn btn-primary full-width">Confirm Handover Schedule</button>
    </form>
  `;
  document.getElementById("action-modal").classList.remove("hidden");
}

async function submitHandover(e, matchId) {
  e.preventDefault();
  const res = await api(`/api/matches/${matchId}/handover`, {
    method: "POST",
    body: JSON.stringify({
      location: document.getElementById("ho-loc").value,
      handover_time: document.getElementById("ho-time").value,
      notes: document.getElementById("ho-notes").value,
    }),
  });
  closeActionModal();
  showToast(`Handover scheduled! Pickup Code: ${res.handover_details.pickup_code}`);
  loadMatches();
  loadNotifications();
}

async function confirmRecovery(matchId) {
  await api(`/api/matches/${matchId}/recover`, { method: "POST" });
  showToast("Item marked as recovered! Both reports resolved.");
  loadMatches();
  loadStats();
  loadItems();
}

function closeActionModal() {
  document.getElementById("action-modal").classList.add("hidden");
}

async function loadMyReports() {
  const list = document.getElementById("my-items-list");
  if (!state.user) {
    list.innerHTML = `<p class="subtitle">Please sign in to manage your reports.</p>`;
    return;
  }
  const data = await api("/api/items?mine=true");
  list.innerHTML = data.items.length
    ? data.items.map(i => renderItemCard(i, true)).join("")
    : `<p class="subtitle">You haven't submitted any reports yet.</p>`;
}

async function updateItemStatus(itemId, statusVal) {
  await api(`/api/items/${itemId}/status`, {
    method: "PATCH",
    body: JSON.stringify({ status: statusVal }),
  });
  showToast(`Report updated to ${statusVal}.`);
  loadMyReports();
  loadItems();
}

async function deleteItem(itemId) {
  await api(`/api/items/${itemId}`, { method: "DELETE" });
  showToast("Report deleted.");
  loadMyReports();
  loadItems();
  loadStats();
}

async function updateProfile(e) {
  e.preventDefault();
  if (!state.user) return openAuthModal("login");
  const res = await api("/api/auth/me", {
    method: "PUT",
    body: JSON.stringify({
      name: document.getElementById("prof-name").value,
      contact_info: document.getElementById("prof-contact").value,
    }),
  });
  state.user = res.user;
  renderAuthArea();
  showToast("Profile updated.");
}

async function loadAdminOverview() {
  if (!state.user || state.user.role !== "admin") return;
  const data = await api("/api/admin/overview");
  document.getElementById("admin-users-table").innerHTML = `
    <h3 style="margin-bottom:12px;">Registered Users (${data.users.length})</h3>
    <table>
      <thead><tr><th>ID</th><th>Name</th><th>Email</th><th>Contact</th><th>Role</th></tr></thead>
      <tbody>
        ${data.users.map(u => `
          <tr>
            <td>#${u.id}</td>
            <td>${escapeHtml(u.name)}</td>
            <td>${escapeHtml(u.email)}</td>
            <td>${escapeHtml(u.contact_info || "—")}</td>
            <td><span class="badge badge-cat">${escapeHtml(u.role)}</span></td>
          </tr>
        `).join("")}
      </tbody>
    </table>
  `;
}

async function loadNotifications() {
  if (!state.user) return;
  const data = await api("/api/notifications");
  const unread = data.notifications.filter(n => !n.is_read).length;
  const badge = document.getElementById("notif-badge");
  badge.textContent = unread;
  badge.classList.toggle("hidden", unread === 0);

  const list = document.getElementById("notif-list");
  list.innerHTML = data.notifications.length
    ? data.notifications.map(n => `
        <div class="notif-item ${n.is_read ? "" : "unread"}" onclick="readNotif(${n.id})">
          <strong>${escapeHtml(n.title)}</strong>
          <div style="color:var(--text-muted);margin-top:2px;">${escapeHtml(n.message)}</div>
        </div>
      `).join("")
    : `<div class="notif-item">No notifications yet.</div>`;
}

function toggleNotifPanel() {
  document.getElementById("notif-dropdown").classList.toggle("hidden");
}

async function readNotif(id) {
  await api(`/api/notifications/${id}/read`, { method: "POST" });
  loadNotifications();
}

async function markAllRead() {
  await api("/api/notifications/read-all", { method: "POST" });
  loadNotifications();
}

function openAuthModal(mode = "login") {
  state.authMode = mode;
  updateAuthModalUI();
  document.getElementById("auth-modal").classList.remove("hidden");
}

function closeAuthModal() {
  document.getElementById("auth-modal").classList.add("hidden");
}

function toggleAuthMode() {
  state.authMode = state.authMode === "login" ? "register" : "login";
  updateAuthModalUI();
}

function updateAuthModalUI() {
  const isReg = state.authMode === "register";
  document.getElementById("auth-modal-title").textContent = isReg ? "Create FINDORA Account" : "Sign In to FINDORA";
  document.getElementById("auth-name-field").classList.toggle("hidden", !isReg);
  document.getElementById("auth-contact-field").classList.toggle("hidden", !isReg);
  document.getElementById("auth-submit-btn").textContent = isReg ? "Create Account" : "Sign In";
  document.getElementById("auth-toggle-btn").textContent = isReg ? "Already have an account? Sign In" : "Need an account? Register";
  document.getElementById("auth-error").classList.add("hidden");
}

async function demoLogin(email, password) {
  document.getElementById("auth-email").value = email;
  document.getElementById("auth-password").value = password;
  state.authMode = "login";
  await submitAuth(new Event("submit"));
}

async function submitAuth(e) {
  e.preventDefault();
  const errEl = document.getElementById("auth-error");
  errEl.classList.add("hidden");
  const email = document.getElementById("auth-email").value;
  const password = document.getElementById("auth-password").value;

  try {
    let data;
    if (state.authMode === "register") {
      data = await api("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({
          name: document.getElementById("auth-name").value,
          email,
          password,
          contact_info: document.getElementById("auth-contact").value,
        }),
      });
    } else {
      data = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
    }
    state.token = data.token;
    state.user = data.user;
    localStorage.setItem("findora_token", state.token);
    closeAuthModal();
    renderAuthArea();
    loadItems();
    loadMatches();
    loadNotifications();
    showToast(`Welcome, ${state.user.name}!`);
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  }
}

init();
