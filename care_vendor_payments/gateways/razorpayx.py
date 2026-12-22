import hashlib
import hmac
import re

import requests

from .base import ManualGateway, PayoutRefused, PayoutUnknown

API = "https://api.razorpay.com/v1/payouts"
# https://razorpay.com/docs/api/x/payout-composite/create/vpa.md
STATES = {
    "queued": "processing", "pending": "processing", "scheduled": "processing", "processing": "processing", "processed": "paid",
    "rejected": "failed", "cancelled": "failed", "reversed": "failed", "failed": "failed",
}


def _plain(text, length):
    return re.sub(r"[^A-Za-z0-9 ]+", " ", text or "").strip()[:length].strip()


class RazorpayXGateway(ManualGateway):
    def _call(self, method, url, **kwargs):
        company = self.company.sudo()
        if not (company.care_razorpayx_key and company.care_razorpayx_secret and company.care_razorpayx_account):
            raise PayoutRefused("RazorpayX isn't set up")
        try:
            response = requests.request(method, url, auth=(company.care_razorpayx_key, company.care_razorpayx_secret), timeout=30, **kwargs)
            data = response.json()
        except (requests.RequestException, ValueError) as error:
            raise PayoutUnknown(type(error).__name__) from error
        # 409 means the same request is still being handled
        if response.status_code >= 500 or response.status_code in (408, 409, 429):
            raise PayoutUnknown(f"HTTP {response.status_code}")
        if not response.ok:
            raise PayoutRefused((data.get("error") or {}).get("description") or f"HTTP {response.status_code}")
        return data

    def send(self, payment):
        partner = payment.partner_id
        name = (payment.bank_id.acc_holder_name or partner.name)[:50].strip()
        if payment.mode == "upi":
            account = {"account_type": "vpa", "vpa": {"address": payment.upi_id}}
        else:
            bank = payment.bank_id
            account = {"account_type": "bank_account", "bank_account": {"name": name, "ifsc": bank._care_ifsc(), "account_number": bank.sanitized_acc_number}}
        contact = {"name": name, "type": "vendor", "reference_id": f"partner-{partner.id}"}
        if partner.email:
            contact["email"] = partner.email
        body = {
            "account_number": self.company.sudo().care_razorpayx_account,
            "amount": round(payment.amount * 100),
            "currency": payment.currency_id.name,
            "mode": payment.mode.upper(),
            "purpose": "vendor bill",
            "fund_account": {**account, "contact": contact},
            "queue_if_low_balance": True,
            "reference_id": payment._gateway_reference(),
            "narration": _plain(payment.bill_number or payment.name, 30),
        }
        return self.parse(self._call("POST", API, json=body, headers={"X-Payout-Idempotency": payment._idempotency_key()}))

    def status(self, payment):
        return self.parse(self._call("GET", f"{API}/{payment.gateway_id}"))

    @staticmethod
    def parse(payout):
        details = payout.get("status_details") or {}
        return {
            # A status that is new to us isn't taken as paid or failed
            "state": STATES.get(payout.get("status"), "processing"),
            "id": payout.get("id"),
            "reference": payout.get("utr"),
            "error": details.get("description") or payout.get("failure_reason"),
        }

    @staticmethod
    def is_genuine(secret, body, signature):
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected.encode(), (signature or "").encode())
