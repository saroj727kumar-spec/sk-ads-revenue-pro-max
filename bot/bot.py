"""Minimal Telegram bot: /start -> WebApp button (referral param passthrough).
Env: BOT_TOKEN, MINI_APP_URL (https frontend URL). Long polling."""
import asyncio, os
import httpx

TOKEN = os.environ["BOT_TOKEN"]
MINI_APP_URL = os.environ["MINI_APP_URL"]
API = f"https://api.telegram.org/bot{TOKEN}"

async def main():
    offset = 0
    async with httpx.AsyncClient(timeout=40) as c:
        print("Bot polling…")
        while True:
            r = await c.get(f"{API}/getUpdates", params={"offset": offset, "timeout": 30})
            for upd in r.json().get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message") or {}
                text = msg.get("text", "")
                chat = (msg.get("chat") or {}).get("id")
                if not chat or not text.startswith("/start"):
                    continue
                parts = text.split(maxsplit=1)
                start_param = parts[1].strip() if len(parts) > 1 else ""
                url = MINI_APP_URL + (f"?startapp={start_param}" if start_param else "")
                await c.post(f"{API}/sendMessage", json={
                    "chat_id": chat,
                    "text": "Welcome to SK ADS REVENUE PRO MAX 🚀\nWatch ads, earn coins, withdraw via UPI.",
                    "reply_markup": {"inline_keyboard": [[
                        {"text": "▶️ Open SK ADS", "web_app": {"url": url}}]]}})

if __name__ == "__main__":
    asyncio.run(main())
