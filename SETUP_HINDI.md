# SK ADS REVENUE PRO MAX — Setup Guide (Android Phone se)

Boss, ye poora setup phone se ho jayega, laptop nahi chahiye.
**Rule: koi bhi secret/key/token chat me kabhi mat bhejna.** Keys sirf
Render/Supabase ke dashboard me paste karni hain.

Order yahi rakho: 1 Bot → 2 Supabase → 3 Backend deploy → 4 Frontend host →
5 Admin banao → 6 Monetag → 7 Test. RazorpayX sabse last (optional).

---

## Step 1 — Telegram Bot (BotFather)
1. Telegram me **@BotFather** kholo → `/newbot` → naam: `SK ADS REVENUE PRO MAX`
   → username kuch aisa jo free ho, jaise `SKAdsRevenueProMaxBot`.
2. BotFather ek **token** dega (123456:ABC...). Ye BOT_TOKEN hai — copy karke
   apne paas safe rakho, chat me mat bhejo.
3. Abhi Mini App URL baad me set hoga (Step 4 ke baad):
   BotFather → `/mybots` → apna bot → **Bot Settings → Menu Button →
   Configure menu button** → frontend ka HTTPS URL paste karo → button text
   `▶️ Open SK ADS`.
   (Ya `/newapp` se proper Mini App bhi bana sakte ho — URL wahi frontend wala.)

## Step 2 — Supabase Database (free)
1. Browser me **supabase.com** → GitHub/Google se login → **New project**
   (region: Mumbai/Singapore, strong DB password set karo aur safe rakho).
2. Project khulne ke baad left menu **SQL Editor → New query**.
3. Is project ki `database/schema.sql` file ka poora text copy karke paste
   karo → **Run**. "Success" aana chahiye. (Tables + settings seed ban jayenge.)
4. **Project Settings → Database → Connection string → URI** me
   **Transaction pooler** wala URL copy karo (port 6543 wala). Usme
   `[YOUR-PASSWORD]` ki jagah apna DB password hoga. Yehi `DATABASE_URL` hai.

## Step 3 — Backend Deploy (Render free)
1. Code ko GitHub par upload karo (phone browser se github.com → New repo →
   files upload; ya Termux se git push — neeche Termux section hai).
2. **render.com** → login → **New → Web Service** → apna GitHub repo chuno.
   Root Directory: `backend` | Build: `pip install -r requirements.txt` |
   Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT` | Plan: Free.
   (Repo me `backend/render.yaml` hai, Blueprint se bhi ho jayega.)
3. **Environment** tab me ye variables add karo:
   | Variable | Value kahan se |
   |---|---|
   | `DATABASE_URL` | Step 2 ka pooler URL |
   | `BOT_TOKEN` | Step 1 ka BotFather token |
   | `BOT_USERNAME` | Bot ka username (bina @) |
   | `JWT_SECRET` | Khud ek lambi random line banao (30+ characters) |
   | `MONETAG_ZONE_ID` | Step 6 me milega (abhi khaali chhodo) |
   | `MONETAG_SDK_URL` | Step 6 me milega (abhi khaali) |
   | `MONETAG_POSTBACK_SECRET` | Khud lambi random line banao |
   | `CORS_ORIGINS` | Step 4 ke frontend URL (baad me bharna) |
   | `RAZORPAYX_*` | Abhi khaali (Step 8) |
4. Deploy ke baad backend URL milega, jaise
   `https://sk-ads-revenue-pro-max-api.onrender.com`
   Browser me `.../health` kholo — `{"ok":true,...}` aana chahiye.
   Note: Render free plan par server so jata hai, pehli request slow hogi.

## Step 4 — Frontend + Admin Host (free HTTPS)
Option A (GitHub Pages): repo Settings → Pages → branch select karo.
Frontend URL hoga `https://USERNAME.github.io/REPO/frontend/`
aur admin `https://USERNAME.github.io/REPO/admin/`.
Option B: Netlify/Vercel par folder drag-drop.
1. `frontend/config.js` me `SKADS_API_BASE` = Step 3 ka backend URL set karo.
2. Render me `CORS_ORIGINS` = frontend ka origin
   (jaise `https://USERNAME.github.io`) set karke redeploy karo.
3. BotFather me Menu Button URL = frontend URL set karo (Step 1.3).

## Step 5 — Admin Account Banao
Termux (ya Render Shell) me:
```
cd backend
pip install -r requirements.txt
DATABASE_URL="Step2-wala-url" python scripts/create_admin.py boss
```
Password puchega (10+ characters) — yehi Admin Panel login hai.
Admin Panel kholo (`/admin/` URL), backend URL + username/password daalo.
Settings me reward values review karo — default values sirf placeholder hain,
apne ad revenue ke hisaab se set karo. Payment mode abhi **manual** rakho.

## Step 6 — Monetag Ads Activate Karo
1. **monetag.com** par publisher account banao, apna Telegram Mini App add karo.
2. **Rewarded Interstitial** zone banao (Telegram Mini App format).
   Zone ke SDK code me milega:
   `<script src="https://DOMAIN/sdk.js" data-zone="ZONE_ID" data-sdk="show_ZONE_ID"></script>`
   - `MONETAG_ZONE_ID` = ZONE_ID number
   - `MONETAG_SDK_URL` = `https://DOMAIN/sdk.js` (poora src)
   Dono Render Environment me daalo → redeploy.
3. Monetag zone settings me **Postback URL** ye paste karo
   (BACKEND = apna Render URL, SECRET = Step 3 wala MONETAG_POSTBACK_SECRET):
   ```
   https://BACKEND/api/postback/monetag?secret=SECRET&ymid={ymid}&zone_id={zone_id}&sub_zone_id={sub_zone_id}&event_type={event_type}&reward_event_type={reward_event_type}&estimated_price={estimated_price}&telegram_id={telegram_id}&request_var={request_var}
   ```
4. Admin Panel → Ad Providers → Monetag **Enable** karo.
   Ab app me "Watch Ad & Earn" live hoga. Coins tabhi credit honge jab
   Monetag server `valued` postback bhejega — click par kabhi nahi.

## Step 7 — Testing Checklist
- [ ] Bot se Mini App kholo → dashboard 0 coins dikhe (fake balance nahi).
- [ ] Browser me direct frontend URL kholo → "Open inside Telegram" screen.
- [ ] Daily check-in claim → coins badhe; dobara claim → "Already checked in".
- [ ] Real ad dekho pura → kuch seconds me "+coins credited (server verified)".
- [ ] Admin → stats me ads_credited + publisher revenue (estimated) dikhe.
- [ ] Referral link dost ko bhejo → dost pehla verified ad dekhe tabhi
      referral coins milein.
- [ ] Minimum coins par UPI withdrawal request → Admin queue me aaye →
      khud UPI pay karke **Mark Paid** + UTR daalo → user history me paid dikhe.
- [ ] Ek withdrawal reject karke dekho → coins user ko wapas milne chahiye.

## Step 8 — RazorpayX Auto Payout (Optional, Baad Me)
⚠️ Auto payment tab tak ON nahi hoga jab tak RazorpayX account, **KYC,
payout activation** aur API keys ready na hon. Tab tak manual mode hi chalega
— app kabhi fake "paid" nahi dikhayega.
1. razorpay.com → RazorpayX account → KYC complete → payouts activate karwao.
2. Dashboard se `RAZORPAYX_KEY_ID`, `RAZORPAYX_KEY_SECRET`,
   `RAZORPAYX_ACCOUNT_NUMBER` Render env me daalo.
3. RazorpayX webhook banao: URL `https://BACKEND/api/webhooks/razorpayx`,
   events `payout.processed`, `payout.failed`, `payout.reversed`;
   webhook secret = `RAZORPAYX_WEBHOOK_SECRET` env me daalo.
4. Admin Panel → Settings → payment mode **auto** → Save.
   (Keys na hon to app auto mode save hi nahi karne dega.)

## Termux Local Run (Testing ke liye)
```
pkg install python git
git clone <apna-repo-url>
cd <repo>/backend
pip install -r requirements.txt
cp .env.example .env   # nano .env se values bharo
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Bot chalana ho to dusre Termux session me:
```
cd <repo>/bot && pip install -r requirements.txt
BOT_TOKEN="..." MINI_APP_URL="https://frontend-url" python bot.py
```

## Har Env Variable ka Matlab
- `DATABASE_URL` — Supabase Postgres pooler connection (Step 2)
- `BOT_TOKEN` — BotFather token; initData verify karne ke kaam aata hai
- `BOT_USERNAME` — referral link banane ke liye
- `JWT_SECRET` — login session token sign karne ki secret
- `MONETAG_ZONE_ID` / `MONETAG_SDK_URL` — Monetag zone (Step 6)
- `MONETAG_POSTBACK_SECRET` — fake postback rokne ki secret
- `CORS_ORIGINS` — sirf apni frontend site ko API use karne dena
- `RAZORPAYX_*` — auto payout keys (Step 8, KYC ke baad hi)

## Sachchi Limits
- Ads/revenue Monetag approval + real traffic par depend hai; fixed earning
  ka koi promise nahi hai.
- Render free tier slow/so sakta hai; users badhne par paid plan lagega.
- Database backup: Supabase free me limited hai; Admin CSV export time-time
  par lete raho, aur Supabase dashboard se backup check karo.
