"use strict";
const tg = window.Telegram && window.Telegram.WebApp;
const API = (window.SKADS_API_BASE || "").replace(/\/$/, "");
let token = null, cfg = null, dash = null, monetagReady = false;
const $ = (id) => document.getElementById(id);
const fmt = (n) => Number(n || 0).toLocaleString("en-IN");

async function api(path, opts = {}) {
  let lastErr = null;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const r = await fetch(API + path, {
        method: opts.method || "GET",
        headers: { "Content-Type": "application/json",
                   ...(token ? { Authorization: "Bearer " + token } : {}) },
        body: opts.body ? JSON.stringify(opts.body) : undefined,
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.detail || ("Server error " + r.status));
      return data;
    } catch (e) {
      // Server (free plan) soya hua ho to jagane me time lagta hai — dobara try karo.
      if (e instanceof TypeError) {
        lastErr = new Error("Server jag raha hai… 10 second baad dobara try karo.");
        await new Promise(res => setTimeout(res, 6000));
        continue;
      }
      throw e;
    }
  }
  throw lastErr || new Error("Network problem, dobara try karo.");
}
function animateNum(el, to) {
  const from = 0, t0 = performance.now();
  const step = (t) => { const k = Math.min(1, (t - t0) / 700);
    el.textContent = fmt(Math.round(from + (to - from) * k));
    if (k < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}
function txRows(list) {
  if (!list || !list.length) return '<div class="row">No transactions yet</div>';
  return list.map(t => `<div class="row"><div>${t.type.replace(/_/g, " ")}
    <small>${new Date(t.created_at).toLocaleString("en-IN")}${t.note ? " • " + t.note : ""}</small></div>
    <div class="${t.amount_coins >= 0 ? "pos" : "neg"}">${t.amount_coins >= 0 ? "+" : ""}${fmt(t.amount_coins)}</div></div>`).join("");
}
function render() {
  if (!dash) return;
  animateNum($("d-available"), dash.available_coins);
  const inr = cfg ? dash.available_coins / cfg.rewards.coins_per_inr : 0;
  $("d-inr").textContent = "≈ ₹" + inr.toFixed(2) + " withdrawable";
  $("d-today").textContent = fmt(dash.today_earnings_coins);
  $("d-lifetime").textContent = fmt(dash.total_earned_coins);
  $("d-ads").textContent = fmt(dash.total_ads_watched);
  $("d-refearn").textContent = fmt(dash.referral_earnings_coins);
  $("d-pending").textContent = fmt(dash.pending_coins);
  $("d-withdrawn").textContent = fmt(dash.total_withdrawn_coins);
  $("d-tx").innerHTML = txRows(dash.recent_transactions);
  $("w-available").textContent = fmt(dash.available_coins);
  $("w-inr").textContent = $("d-inr").textContent;
  $("hdr-user").textContent = dash.username ? "@" + dash.username : (dash.first_name || "");
  $("p-name").textContent = dash.first_name || "SK User";
  $("p-id").textContent = "Telegram ID: " + dash.telegram_id + " • Code: " + dash.referral_code;
  $("p-avatar").textContent = (dash.first_name || "SK").slice(0, 2).toUpperCase();
  const streak = dash.checkin_streak || 0;
  $("streak-note").textContent = streak + (streak === 1 ? " Day" : " Days");
  $("streak-circles").innerHTML = [1,2,3,4,5,6,7].map(n =>
    `<span class="${n <= Math.min(streak, 7) ? "done" : ""}">${n}</span>`).join("");
  $("home-bonus-note").textContent = dash.checked_in_today ? "Claimed ✅ Come tomorrow" : "Claim Now";
  $("home-ads-note").textContent = "Aaj dekhe: " + fmt(dash.ads_watched_today || 0) + " ads • Total: " + fmt(dash.total_ads_watched) + " ads";
  $("task-progress").style.width = Math.min(100, 10 + streak * 12) + "%";
}
async function refresh() { dash = await api("/api/dashboard"); render(); }

function loadMonetag() {
  if (!cfg.ads_live) {
    $("earn-note").textContent = "Ads are not activated yet. No rewards can be earned until the admin enables a verified ad provider.";
    $("btn-watch").disabled = true; $("btn-watch").textContent = "Ads Not Activated Yet";
    return;
  }
  const s = document.createElement("script");
  s.src = cfg.monetag_sdk_url;
  s.dataset.zone = cfg.monetag_zone_id;
  s.dataset.sdk = "show_" + cfg.monetag_zone_id;
  s.onload = () => { monetagReady = typeof window["show_" + cfg.monetag_zone_id] === "function"; };
  s.onerror = () => { $("ad-status").textContent = "Ad SDK failed to load. Check connection and retry."; };
  document.head.appendChild(s);
}

async function watchAd() {
  const btn = $("btn-watch"), st = $("ad-status");
  btn.disabled = true; st.textContent = "Preparing ad…";
  try {
    if (!monetagReady) throw new Error("Ad SDK still loading, wait a few seconds and retry.");
    const session = await api("/api/ads/session", { method: "POST" });
    st.textContent = "Ad loading… watch it fully.";
    const show = window["show_" + cfg.monetag_zone_id];
    try {
      await show({ type: "end", ymid: session.ymid, requestVar: session.request_var });
    } catch (e) {
      st.textContent = (String(e).includes("Empty feed"))
        ? "No ad available right now. Try again in a few minutes — no coins were deducted."
        : "Ad could not be shown. No reward for incomplete ads.";
      return;
    }
    // Frontend promise is NOT proof: poll server until postback credits.
    st.textContent = "Ad finished. Verifying reward with server…";
    for (let i = 0; i < 15; i++) {
      await new Promise(r => setTimeout(r, 2000));
      const s = await api("/api/ads/status/" + session.ymid);
      if (s.status === "credited") {
        st.textContent = "✅ +" + fmt(s.reward_coins) + " coins credited (server verified).";
        await refresh(); return;
      }
      if (s.status === "non_valued") {
        st.textContent = "This ad view was marked non-valued by the ad network, so no coins were credited.";
        return;
      }
    }
    st.textContent = "Verification is still pending. Coins credit automatically if the ad network confirms — check Home in a few minutes.";
  } catch (e) { st.textContent = e.message; }
  finally { btn.disabled = false; }
}

async function loadReferrals() {
  const r = await api("/api/referrals");
  $("ref-link").textContent = r.referral_link || "Bot username not configured yet";
  $("ref-total").textContent = fmt(r.total_invited);
  $("ref-qualified").textContent = fmt(r.qualified);
  $("ref-earned").textContent = fmt(r.earned_coins);
  $("ref-history").innerHTML = r.history.length ? r.history.map(h =>
    `<div class="row"><div>${h.first_name || h.username || "Friend"}
     <small>${new Date(h.created_at).toLocaleDateString("en-IN")}</small></div>
     <div>${h.qualified_at ? "✅ +" + fmt(h.reward_coins) : "⏳ pending"}</div></div>`).join("")
    : '<div class="row">No referrals yet</div>';
  $("btn-copy-ref").onclick = async () => {
    if (!r.referral_link) return;
    try { await navigator.clipboard.writeText(r.referral_link); }
    catch (_) { /* clipboard may be blocked; link is visible to copy manually */ }
    $("ref-status").textContent = "Link copied. Share it with friends!";
  };
}
async function loadWallet() {
  const [wds, txs] = await Promise.all([api("/api/withdrawals"), api("/api/transactions")]);
  $("w-history").innerHTML = wds.length ? wds.map(w =>
    `<div class="row"><div>₹${Number(w.amount_inr).toFixed(2)} • ${w.upi_id}
     <small>${new Date(w.created_at).toLocaleString("en-IN")}${w.utr_reference ? " • UTR " + w.utr_reference : ""}${w.reject_reason ? " • " + w.reject_reason : ""}</small></div>
     <div>${w.status}</div></div>`).join("") : '<div class="row">No withdrawals yet</div>';
  $("w-tx").innerHTML = txRows(txs);
}

function goTab(name) {
  document.querySelectorAll(".tab").forEach(x => x.classList.remove("active"));
  document.querySelectorAll("#bottom-nav button").forEach(x =>
    x.classList.toggle("active", x.dataset.tab === name));
  const page = $("tab-" + name);
  if (page) { void page.offsetWidth; page.classList.add("active"); }
  window.scrollTo({ top: 0 });
  if (name === "refer") loadReferrals().catch(e => $("ref-status").textContent = e.message);
  if (name === "wallet") loadWallet().catch(e => $("wd-status").textContent = e.message);
  if (name === "home") refresh().catch(() => {});
}
document.querySelectorAll("#bottom-nav button").forEach(b => b.onclick = () => goTab(b.dataset.tab));
$("btn-watch").onclick = watchAd;
$("btn-checkin").onclick = async () => {
  try {
    const r = await api("/api/checkin", { method: "POST" });
    $("checkin-status").textContent = "✅ +" + fmt(r.coins) + " coins claimed.";
    showPopup("🎁", "Daily Bonus Mila!", "+" + fmt(r.coins) + " coins tumhare balance me jud gaye. Kal phir aana!");
    await refresh();
  } catch (e) { $("checkin-status").textContent = e.message; }
};
$("btn-withdraw").onclick = async () => {
  const btn = $("btn-withdraw"); btn.disabled = true;
  try {
    const r = await api("/api/withdrawals", { method: "POST", body: {
      coins: parseInt($("wd-coins").value, 10), upi_id: $("wd-upi").value.trim() } });
    $("wd-status").textContent = "✅ ₹" + Number(r.amount_inr).toFixed(2) + " — " + r.note;
    await refresh(); await loadWallet();
  } catch (e) { $("wd-status").textContent = e.message; }
  finally { btn.disabled = false; }
};

(async function boot() {
  if (tg) { tg.ready(); tg.expand(); }
  const initData = tg && tg.initData;
  if (!initData) {
    $("splash").classList.add("hidden"); $("blocked").classList.remove("hidden"); return;
  }
  try {
    cfg = await api("/api/config");
    const startParam = (tg.initDataUnsafe && tg.initDataUnsafe.start_param) ||
      new URLSearchParams(location.search).get("startapp") || "";
    const auth = await api("/api/auth/telegram", { method: "POST",
      body: { init_data: initData, start_param: startParam } });
    token = auth.token; dash = auth.dashboard;
    $("earn-reward").textContent = "+" + fmt(cfg.rewards.ad_reward_coins) + " coins / ad";
    $("checkin-note").textContent = "Claim +" + fmt(cfg.rewards.checkin_coins) + " coins once per day (IST).";
    $("ref-reward").textContent = fmt(cfg.rewards.referral_reward_coins);
    $("w-rules").textContent = "Minimum " + fmt(cfg.rewards.min_withdraw_coins) + " coins • " +
      fmt(cfg.rewards.coins_per_inr) + " coins = ₹1 • Mode: " + cfg.payment_mode;
    loadMonetag(); render();
    // Channel gate: must join @skadsrevenue before using the app.
    try {
      const gate = await api("/api/channel-check");
      if (!gate.joined) {
        if (gate.channel_link) $("gate-join").href = gate.channel_link;
        $("channel-gate").style.display = "flex";
      }
    } catch (_) { /* never lock users out on a check error */ }
    setTimeout(() => { $("splash").classList.add("hidden"); $("app").classList.remove("hidden"); }, 900);
  } catch (e) {
    $("splash-msg").textContent = "Login failed: " + e.message + " — close and reopen the app.";
  }
})();

// ---------- Spin Wheel ----------
const SPIN_SEGMENTS = [0, 2, 5, 10, 15, 20, 50];
let wheelAngle = 0;
(function drawWheel() {
  const wheel = $("wheel"); if (!wheel) return;
  const seg = 360 / SPIN_SEGMENTS.length;
  SPIN_SEGMENTS.forEach((coins, i) => {
    const label = document.createElement("span");
    label.textContent = coins === 0 ? "😢 0" : coins + " 🪙";
    label.style.transform = `rotate(${i * seg + seg / 2 - 90}deg) translate(72px) rotate(90deg) translate(-50%,-50%)`;
    wheel.appendChild(label);
  });
  api("/api/spin").then(r => {
    $("spin-note").textContent = `Win up to 50 coins! Spins left today: ${r.spins_left}/${r.daily_limit}`;
  }).catch(() => {});
})();
$("btn-spin").onclick = async () => {
  const btn = $("btn-spin"); btn.disabled = true;
  $("spin-status").textContent = "Spinning…";
  try {
    const r = await api("/api/spin", { method: "POST", body: {} });
    const idx = SPIN_SEGMENTS.indexOf(r.prize_coins);
    const seg = 360 / SPIN_SEGMENTS.length;
    const target = 360 - (idx * seg + seg / 2);
    wheelAngle += 360 * 6 + ((target - (wheelAngle % 360) + 360) % 360);
    $("wheel").style.transform = `rotate(${wheelAngle}deg)`;
    setTimeout(() => {
      $("spin-status").textContent = r.prize_coins > 0
        ? `🎉 You won ${r.prize_coins} coins! Balance: ${fmt(r.balance)}`
        : "😢 Better luck next spin!";
      $("spin-note").textContent = `Win up to 50 coins! Spins left today: ${r.spins_left}/3`;
      refresh().catch(() => {});
      btn.disabled = r.spins_left <= 0;
    }, 4400);
  } catch (e) {
    $("spin-status").textContent = e.message;
    btn.disabled = false;
  }
};

// ---------- Referral Milestones ----------
async function renderMilestones(r) {
  const box = $("ref-milestones"); if (!box || !r.milestones) return;
  box.innerHTML = r.milestones.map(ms => {
    const done = Math.min(r.total_invited, ms.invites);
    const pct = Math.round(done / ms.invites * 100);
    const reached = r.total_invited >= ms.invites;
    return `<div class="row" style="display:block">
      <div style="display:flex;justify-content:space-between"><b>${ms.prize}</b>
      <span>${done}/${ms.invites} invites</span></div>
      <div class="progress"><i style="width:${pct}%"></i></div>
      ${reached ? `<button class="btn-primary" data-claim="${ms.invites}">🏆 Claim Prize</button>`
                : `<small>Invite ${ms.invites - r.total_invited} more friends to unlock</small>`}
    </div>`;
  }).join("");
  box.querySelectorAll("[data-claim]").forEach(b => b.onclick = async () => {
    b.disabled = true;
    try {
      const res = await api("/api/referrals/claim", { method: "POST",
        body: { invites: parseInt(b.dataset.claim, 10) } });
      $("ref-status").textContent = res.message;
    } catch (e) { $("ref-status").textContent = e.message; b.disabled = false; }
  });
}
const _loadReferrals = loadReferrals;
loadReferrals = async function () {
  await _loadReferrals();
  const r = await api("/api/referrals");
  renderMilestones(r);
};

$("gate-check").onclick = async () => {
  $("gate-status").textContent = "Checking…";
  try {
    const gate = await api("/api/channel-check");
    if (gate.joined) {
      $("channel-gate").style.display = "none";
    } else {
      $("gate-status").textContent = "❌ Abhi join nahi dikha. Pehle Join Channel dabao, join karo, phir ye button dabao.";
    }
  } catch (e) { $("gate-status").textContent = e.message; }
};

// Quick Access + menu rows navigate like bottom nav
document.querySelectorAll("[data-go]").forEach(el => el.onclick = () => goTab(el.dataset.go));

// ---------- Home direct actions ----------
$("home-bonus").onclick = async () => {
  if (dash && dash.checked_in_today) {
    $("home-bonus-note").textContent = "Claimed ✅ Come tomorrow"; return;
  }
  $("home-bonus-note").textContent = "Claiming…";
  try {
    const r = await api("/api/checkin", { method: "POST" });
    $("home-bonus-note").textContent = "🎉 +" + fmt(r.coins) + " coins claimed!";
    showPopup("🎁", "Daily Bonus Mila!", "+" + fmt(r.coins) + " coins tumhare balance me jud gaye. Kal phir aana!");
    await refresh();
  } catch (e) {
    $("home-bonus-note").textContent = e.message;
    showPopup("⏰", "Aaj ka bonus ho gaya", "Aaj ka Daily Bonus pehle hi claim ho chuka hai. Kal phir milega!");
  }
};
$("home-watch").onclick = () => { goTab("earn"); watchAd(); };
$("home-more").onclick = () => {
  goTab("earn");
  setTimeout(() => $("scratch-card").scrollIntoView({ behavior: "smooth" }), 120);
};

// ---------- Scratch Card ----------
let scratchPrize = null, scratching = false;
function paintScratchCover() {
  const cv = $("scratch-canvas"), ctx = cv.getContext("2d");
  const grad = ctx.createLinearGradient(0, 0, 280, 150);
  grad.addColorStop(0, "#ffc107"); grad.addColorStop(1, "#ff8f00");
  ctx.globalCompositeOperation = "source-over";
  ctx.fillStyle = grad; ctx.fillRect(0, 0, 280, 150);
  ctx.fillStyle = "#1a1200"; ctx.font = "900 24px system-ui";
  ctx.textAlign = "center"; ctx.fillText("🎫 SCRATCH HERE", 140, 82);
}
paintScratchCover();
$("btn-scratch").onclick = async () => {
  const btn = $("btn-scratch"); btn.disabled = true;
  $("scratch-status").textContent = "Card taiyaar ho raha hai… ungli se scratch karo!";
  try {
    const r = await api("/api/scratch", { method: "POST", body: {} });
    scratchPrize = r.prize_coins;
    $("scratch-prize").textContent = r.prize_coins > 0 ? "🪙 " + r.prize_coins : "😢 0";
    paintScratchCover();
    $("scratch-status").textContent = "👆 Upar wale gold hisse ko ungli se ghiso!";
    setTimeout(() => {
      $("scratch-canvas").getContext("2d").clearRect(0, 0, 280, 150);
      $("scratch-status").textContent = r.prize_coins > 0
        ? "🎉 " + r.prize_coins + " coins jeete! Balance: " + fmt(r.balance)
        : "😢 Is baar kuch nahi. Kal phir try karo!";
      if (r.prize_coins > 0) showPopup("🎫", "Scratch Card Jeeta!", "+" + r.prize_coins + " coins mile! Balance: " + fmt(r.balance) + " coins.");
      else showPopup("😢", "Is baar kuch nahi", "Scratch card me is baar coins nahi mile. Kal naya card milega!");
      refresh().catch(() => {});
    }, 6000);
  } catch (e) {
    $("scratch-status").textContent = e.message;
    if (e.message.includes("scratch card ho gaya") || e.message.includes("extra card"))
      showPopup("⏰", "Aaj ka card ho gaya", e.message);
    else
      showPopup("📡", "Server jag raha hai", "Thodi der ruko aur dobara Scratch Karo dabao. Tumhara card gaya nahi hai.");
    btn.disabled = false;
  }
};
(function scratchTouch() {
  const cv = $("scratch-canvas");
  const erase = (e) => {
    if (scratchPrize === null) return;
    const rect = cv.getBoundingClientRect();
    const t = e.touches ? e.touches[0] : e;
    const x = (t.clientX - rect.left) * (280 / rect.width);
    const y = (t.clientY - rect.top) * (150 / rect.height);
    const ctx = cv.getContext("2d");
    ctx.globalCompositeOperation = "destination-out";
    ctx.beginPath(); ctx.arc(x, y, 26, 0, Math.PI * 2); ctx.fill();
  };
  cv.addEventListener("touchmove", (e) => { e.preventDefault(); erase(e); }, { passive: false });
  cv.addEventListener("mousemove", (e) => { if (e.buttons) erase(e); });
  cv.addEventListener("touchstart", erase, { passive: true });
})();

// ---------- Popup ----------
function showPopup(icon, title, msg) {
  $("popup-icon").textContent = icon;
  $("popup-title").textContent = title;
  $("popup-msg").textContent = msg;
  const card = $("popup-card");
  card.style.animation = "none"; void card.offsetWidth; card.style.animation = "";
  $("popup").style.display = "flex";
}
$("popup-ok").onclick = () => { $("popup").style.display = "none"; };
$("popup").onclick = (e) => { if (e.target === $("popup")) $("popup").style.display = "none"; };

// ---------- Extra mauka ad par ----------
async function watchExtraAd(purpose, statusEl, doneMsg) {
  const st = $(statusEl);
  try {
    if (!monetagReady) throw new Error("Ad abhi load ho raha hai, kuch second ruko.");
    st.textContent = "Ad taiyaar ho raha hai…";
    const session = await api("/api/ads/session", { method: "POST", body: { purpose } });
    const show = window["show_" + cfg.monetag_zone_id];
    try { await show({ type: "end", ymid: session.ymid, requestVar: session.request_var }); }
    catch (e) {
      st.textContent = String(e).includes("Empty feed")
        ? "Abhi koi ad nahi mila. Kuch minute baad try karo."
        : "Ad pura nahi dekha, extra mauka nahi mila.";
      return;
    }
    st.textContent = "Ad ho gaya. Server se confirm ho raha hai…";
    for (let i = 0; i < 15; i++) {
      await new Promise(r => setTimeout(r, 2000));
      const s = await api("/api/ads/status/" + session.ymid);
      if (s.status === "credited") {
        st.textContent = doneMsg;
        showPopup("🎉", "Extra Mauka Mil Gaya!", doneMsg);
        await refresh();
        if (purpose === "extra_spin") loadSpin();
        return;
      }
      if (s.status === "non_valued") {
        st.textContent = "Ye ad network ne non-valued kaha, extra mauka nahi mila. Dobara try karo.";
        return;
      }
    }
    st.textContent = "Confirm pending hai — kuch minute me extra mauka apne aap mil jayega.";
  } catch (e) { st.textContent = e.message; }
}
function loadSpin() {
  api("/api/spin").then(r => {
    $("spin-note").textContent = `Win up to 50 coins! Spins left today: ${r.spins_left}/${r.daily_limit}`;
    $("btn-spin").disabled = r.spins_left <= 0;
  }).catch(() => {});
}
$("btn-extra-spin").onclick = () =>
  watchExtraAd("extra_spin", "spin-status", "🎡 1 extra spin mil gaya! Ab Spin Now dabao.");
$("btn-extra-scratch").onclick = () =>
  watchExtraAd("extra_scratch", "scratch-status", "🎫 1 extra scratch card mil gaya! Ab Scratch Karo dabao.");
