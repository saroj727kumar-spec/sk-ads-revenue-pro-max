"use strict";
let API = localStorage.getItem("skads_api"); if (!API || API.includes("your-backend")) API = "https://sk-ads-revenue-pro-max-api.onrender.com"; let token = sessionStorage.getItem("skads_admin") || "";
const $ = (id) => document.getElementById(id);
$("api-base").value = API;
async function api(path, opts = {}) {
  const r = await fetch(API + path, { method: opts.method || "GET",
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || "Error " + r.status);
  return d;
}
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

$("btn-login").onclick = async () => {
  API = $("api-base").value.trim().replace(/\/$/, "");
  localStorage.setItem("skads_api", API);
  try {
    const r = await fetch(API + "/api/admin/login", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: $("u").value, password: $("p").value }) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Login failed");
    token = d.token; sessionStorage.setItem("skads_admin", token);
    $("login").classList.add("hidden"); $("panel").classList.remove("hidden");
    await loadAll();
  } catch (e) { $("login-status").textContent = e.message; }
};

async function loadAll() {
  const s = await api("/api/admin/stats");
  $("stats").innerHTML = Object.entries(s).map(([k, v]) =>
    `<div class="card"><small>${k.replace(/_/g, " ")}</small><b>${v}</b></div>`).join("");
  const cfg = await api("/api/admin/settings");
  const fields = ["ad_reward_coins","daily_ad_limit","ad_cooldown_seconds","checkin_coins",
    "referral_reward_coins","min_withdraw_coins","coins_per_inr"];
  $("settings-form").innerHTML = fields.map(f =>
    `<label>${f.replace(/_/g, " ")}<input id="set-${f}" type="number" step="any" value="${cfg[f]}"></label>`).join("") +
    `<label>payment mode<select id="set-payment_mode">
       <option ${cfg.payment_mode === "manual" ? "selected" : ""}>manual</option>
       <option ${cfg.payment_mode === "auto" ? "selected" : ""}>auto</option></select></label>
     <button class="btn-primary" id="btn-settings">Save Settings</button>
     <p class="status" id="settings-status"></p>`;
  $("btn-settings").onclick = async () => {
    const body = { payment_mode: $("set-payment_mode").value };
    fields.forEach(f => body[f] = Number($("set-" + f).value));
    try { await api("/api/admin/settings", { method: "PUT", body });
      $("settings-status").textContent = "✅ Saved"; }
    catch (e) { $("settings-status").textContent = e.message; }
  };
  const provs = await api("/api/admin/providers");
  $("providers").innerHTML = provs.map(p =>
    `<div class="row"><div>${esc(p.name)}<small>${p.configured ? "configured" : "NOT configured (env vars missing)"}</small></div>
     <button class="btn-sm" data-prov="${p.id}" data-en="${p.enabled}">${p.enabled ? "Disable" : "Enable"}</button></div>`).join("");
  document.querySelectorAll("[data-prov]").forEach(b => b.onclick = async () => {
    try { await api("/api/admin/providers/" + b.dataset.prov,
      { method: "PUT", body: { enabled: b.dataset.en !== "true" } }); loadAll(); }
    catch (e) { alert(e.message); }
  });
  const wds = await api("/api/admin/withdrawals");
  $("wd-table").innerHTML = "<tr><th>Date</th><th>User</th><th>₹</th><th>UPI</th><th>Status</th><th>Actions</th></tr>" +
    wds.map(w => `<tr><td>${new Date(w.created_at).toLocaleString("en-IN")}</td>
      <td>${esc(w.username || w.telegram_id)}</td><td>${w.amount_inr}</td><td>${esc(w.upi_id)}</td>
      <td>${w.status}${w.utr_reference ? "<br>UTR " + esc(w.utr_reference) : ""}</td>
      <td>${["pending","approved"].includes(w.status) ? `
        <a class="btn-sm" style="display:inline-block;text-decoration:none" href="upi://pay?pa=${encodeURIComponent(w.upi_id)}&am=${Number(w.amount_inr).toFixed(2)}&cu=INR&tn=${encodeURIComponent("SK ADS withdrawal")}">💸 Pay ₹${Number(w.amount_inr).toFixed(2)}</a>
        <button class="btn-sm" data-qr="${encodeURIComponent("upi://pay?pa="+w.upi_id+"&am="+Number(w.amount_inr).toFixed(2)+"&cu=INR&tn=SK ADS withdrawal")}">QR Code</button>
        <button class="btn-sm" data-copy="${esc(w.upi_id)}">Copy UPI</button>
        <button class="btn-sm" data-act="approve" data-id="${w.id}">Approve</button>
        <button class="btn-sm" data-act="mark-paid" data-id="${w.id}">Mark Paid</button>
        <button class="btn-sm" data-act="reject" data-id="${w.id}">Reject</button>
        <div class="qr-slot"></div>` : ""}</td></tr>`).join("");
  document.querySelectorAll("[data-qr]").forEach(b => b.onclick = () => {
    const slot = b.parentElement.querySelector(".qr-slot");
    slot.innerHTML = slot.innerHTML ? "" :
      `<img alt="UPI QR" style="width:190px;height:190px;background:#fff;border-radius:12px;padding:8px;margin-top:8px" src="https://api.qrserver.com/v1/create-qr-code/?size=220x220&data=${b.dataset.qr}">`;
  });
  document.querySelectorAll("[data-copy]").forEach(b => b.onclick = async () => {
    await navigator.clipboard.writeText(b.dataset.copy); b.textContent = "Copied ✅";
  });
  document.querySelectorAll("[data-act]").forEach(b => b.onclick = async () => {
    let body = {};
    if (b.dataset.act === "reject") {
      const reason = prompt("Reject reason (user will see it):"); if (!reason) return;
      body = { reason };
    }
    if (b.dataset.act === "mark-paid") {
      const utr = prompt("UPI UTR / transaction reference after paying:"); if (utr === null) return;
      body = { utr_reference: utr };
    }
    try { await api(`/api/admin/withdrawals/${b.dataset.id}/${b.dataset.act}`,
      { method: "POST", body }); loadAll(); }
    catch (e) { alert(e.message); }
  });
  const users = await api("/api/admin/users");
  $("users-table").innerHTML = "<tr><th>User</th><th>Telegram ID</th><th>Available</th><th>Earned</th><th></th></tr>" +
    users.map(u => `<tr><td>${esc(u.first_name || "")} ${u.username ? "@" + esc(u.username) : ""}${u.is_blocked ? " 🚫" : ""}</td>
      <td>${u.telegram_id}</td><td>${u.available_coins}</td><td>${u.total_earned_coins}</td>
      <td><button class="btn-sm" data-user="${u.id}" data-blocked="${u.is_blocked}">${u.is_blocked ? "Unblock" : "Block"}</button></td></tr>`).join("");
  document.querySelectorAll("[data-user]").forEach(b => b.onclick = async () => {
    await api(`/api/admin/users/${b.dataset.user}/${b.dataset.blocked === "true" ? "unblock" : "block"}`,
      { method: "POST" }); loadAll();
  });
  const logs = await api("/api/admin/audit-logs");
  $("audit-table").innerHTML = "<tr><th>Time</th><th>Actor</th><th>Action</th></tr>" +
    logs.map(l => `<tr><td>${new Date(l.created_at).toLocaleString("en-IN")}</td>
      <td>${esc(l.actor)}</td><td>${esc(l.action)}</td></tr>`).join("");
}
$("btn-export").onclick = async () => {
  const r = await fetch(API + "/api/admin/export/withdrawals.csv",
    { headers: { Authorization: "Bearer " + token } });
  const blob = await r.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = "withdrawals.csv"; a.click();
};
if (token && API) { $("login").classList.add("hidden"); $("panel").classList.remove("hidden");
  loadAll().catch(() => { sessionStorage.removeItem("skads_admin"); location.reload(); }); }

$("btn-broadcast").onclick = async () => {
  const msg = $("bc-msg").value.trim();
  if (!msg) { $("bc-status").textContent = "Pehle message likho."; return; }
  if (!confirm("Ye message SAB users ko jayega. Pakka bhejun?")) return;
  const btn = $("btn-broadcast"); btn.disabled = true;
  $("bc-status").textContent = "Bhej raha hoon…";
  try {
    const r = await api("/api/admin/broadcast", { method: "POST", body: { message: msg } });
    $("bc-status").textContent = `✅ Bhej diya! ${r.sent} users ko mila` +
      (r.failed ? `, ${r.failed} ko nahi gaya (bot block hoga)` : "") + ".";
    $("bc-msg").value = "";
  } catch (e) { $("bc-status").textContent = e.message; }
  btn.disabled = false;
};

// ---------- Side menu ----------
function openDrawer(open) {
  $("drawer").classList.toggle("open", open);
  $("drawer-bg").style.display = open ? "block" : "none";
}
$("btn-menu").onclick = () => openDrawer(true);
$("drawer-bg").onclick = () => openDrawer(false);
document.querySelectorAll(".menu-item").forEach(item => item.onclick = () => {
  document.querySelectorAll(".menu-item").forEach(x =>
    x.classList.toggle("active", x === item));
  document.querySelectorAll(".admin-page").forEach(p =>
    p.classList.toggle("active", p.id === "page-" + item.dataset.page));
  openDrawer(false);
  window.scrollTo({ top: 0 });
});
