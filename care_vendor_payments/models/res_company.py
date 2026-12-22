from odoo import fields, models

from ..gateways import GATEWAY_NAMES


class ResCompany(models.Model):
    _inherit = "res.company"

    care_auto_schedule = fields.Boolean(string="Plan Supplier Payments", default=True)
    care_payment_journal_id = fields.Many2one("account.journal", string="Pay Suppliers From")
    care_payout_gateway = fields.Selection(GATEWAY_NAMES, string="Pay Through", default="manual", required=True)
    care_notify_email = fields.Boolean(string="Email Suppliers", default=True)
    care_notify_sms = fields.Boolean(string="Text Suppliers")
    care_razorpayx_account = fields.Char(groups="base.group_system")
    care_razorpayx_key = fields.Char(groups="base.group_system")
    care_razorpayx_secret = fields.Char(groups="base.group_system")
    care_razorpayx_webhook_secret = fields.Char(groups="base.group_system")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    care_auto_schedule = fields.Boolean(related="company_id.care_auto_schedule", readonly=False)
    care_payment_journal_id = fields.Many2one(related="company_id.care_payment_journal_id", readonly=False)
    care_payout_gateway = fields.Selection(related="company_id.care_payout_gateway", readonly=False)
    care_notify_email = fields.Boolean(related="company_id.care_notify_email", readonly=False)
    care_notify_sms = fields.Boolean(related="company_id.care_notify_sms", readonly=False)
    care_razorpayx_account = fields.Char(string="RazorpayX Account Number", related="company_id.care_razorpayx_account", readonly=False)
    care_razorpayx_key = fields.Char(string="Key ID", related="company_id.care_razorpayx_key", readonly=False)
    care_razorpayx_secret = fields.Char(string="Key Secret", related="company_id.care_razorpayx_secret", readonly=False)
    care_razorpayx_webhook_secret = fields.Char(string="Webhook Secret", related="company_id.care_razorpayx_webhook_secret", readonly=False)
