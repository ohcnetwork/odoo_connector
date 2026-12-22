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
        payment = request.env["care.vendor.payment"].sudo().search(
            [("company_id", "=", company.id), ("gateway", "=", "razorpayx"), "|", ("gateway_id", "=", payout.get("id") or "-"), "&", ("gateway_id", "=", False), ("name", "=", payout.get("reference_id") or "-")], limit=1
        )
        # A late message about an attempt that already failed must not touch the new one
        if payment and (payment.gateway_id or payment.state == "processing"):
            payment.lock_for_update()
            payment._apply(RazorpayXGateway.parse(payout))
        return request.make_json_response({"success": True})
