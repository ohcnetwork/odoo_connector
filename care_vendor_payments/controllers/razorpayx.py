import json

from odoo import http
from odoo.http import request

from ..gateways import RazorpayXGateway


class CareRazorpayXController(http.Controller):
    @http.route("/api/care/payout/razorpayx/<int:company_id>", type="http", auth="public", methods=["POST"], csrf=False, save_session=False)
    def webhook(self, company_id, **kwargs):
        """RazorpayX tells us how a payout went. Its signature is all that is trusted."""
        company, body = request.env["res.company"].sudo().browse(company_id).exists(), request.httprequest.get_data()
        secret = company.care_razorpayx_webhook_secret
        if not secret or not RazorpayXGateway.is_genuine(secret, body, request.httprequest.headers.get("X-Razorpay-Signature")):
            return request.make_json_response({"success": False}, status=403)
        payout = json.loads(body).get("payload", {}).get("payout", {}).get("entity") or {}
        Payment, ours = request.env["care.vendor.payment"].sudo(), [("company_id", "=", company.id), ("gateway", "=", "razorpayx")]
        payout_id, reference = payout.get("id"), payout.get("reference_id") or ""
        payment = payout_id and Payment.search([*ours, ("gateway_id", "=", payout_id)], limit=1)
        if not payment:
            # The answer to our request was lost, so the payout's ID isn't known yet
            payment = Payment.search([*ours, ("gateway_id", "=", False), ("state", "=", "processing"), ("name", "=", reference.rpartition("-")[0])], limit=1)
        if payment:
            payment.lock_for_update()
            payment.invalidate_recordset()
            # A late message about an attempt that already failed must not touch the new one
            if payout_id and payment.gateway_id == payout_id or not payment.gateway_id and payment._gateway_reference() == reference:
                payment._apply(RazorpayXGateway.parse(payout))
        return request.make_json_response({"success": True})
