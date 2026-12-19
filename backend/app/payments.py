"""RazorpayX payout integration. Raises NotConfigured until KYC, account
approval, API credentials and payout activation are all complete.
Never reports success without a real provider response."""
import hashlib, hmac, httpx
from .config import settings

class NotConfigured(Exception): pass
class PayoutError(Exception): pass

BASE = "https://api.razorpay.com/v1"

def _auth():
    if not settings.razorpayx_configured:
        raise NotConfigured("RazorpayX is not configured/activated; withdrawal stays pending (manual).")
    return (settings.RAZORPAYX_KEY_ID, settings.RAZORPAYX_KEY_SECRET)

def create_upi_payout(*, name: str, upi_id: str, amount_inr: float, reference_id: str) -> dict:
    auth = _auth()
    with httpx.Client(timeout=30) as c:
        r = c.post(f"{BASE}/contacts", auth=auth, json={
            "name": name or "SK Ads User", "type": "customer", "reference_id": reference_id})
        if r.status_code >= 400: raise PayoutError(f"contact create failed: {r.text[:300]}")
        contact_id = r.json()["id"]
        r = c.post(f"{BASE}/fund_accounts", auth=auth, json={
            "contact_id": contact_id, "account_type": "vpa", "vpa": {"address": upi_id}})
        if r.status_code >= 400: raise PayoutError(f"fund account failed: {r.text[:300]}")
        fund_id = r.json()["id"]
        # Idempotency: reference_id is our withdrawal UUID; RazorpayX dedupes on it.
        r = c.post(f"{BASE}/payouts", auth=auth,
                   headers={"X-Payout-Idempotency": reference_id}, json={
            "account_number": settings.RAZORPAYX_ACCOUNT_NUMBER,
            "fund_account_id": fund_id,
            "amount": int(round(amount_inr * 100)),  # paise
            "currency": "INR", "mode": "UPI", "purpose": "payout",
            "queue_if_low_balance": True, "reference_id": reference_id,
            "narration": "SK Ads Revenue reward payout"})
        if r.status_code >= 400: raise PayoutError(f"payout failed: {r.text[:300]}")
        return r.json()

def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    if not settings.RAZORPAYX_WEBHOOK_SECRET or not signature: return False
    expected = hmac.new(settings.RAZORPAYX_WEBHOOK_SECRET.encode(), raw_body,
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
