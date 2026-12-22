import base64
import csv
import io
import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..gateways import GATEWAYS, PayoutRefused, PayoutUnknown

_logger = logging.getLogger(__name__)

MODES = [("neft", "NEFT"), ("rtgs", "RTGS"), ("imps", "IMPS"), ("upi", "UPI"), ("wire", "Wire Transfer"), ("netbanking", "Bank's Website"), ("card", "Card"), ("cheque", "Cheque"), ("cash", "Cash")]
RTGS_MINIMUM = 200000


class CareVendorPayment(models.Model):
    _name = "care.vendor.payment"
    _description = "Supplier Payment"
    _inherit = ["mail.thread"]
    _order = "date, id"

    # Money that is spoken for
    OPEN_STATES = ("planned", "approved", "processing", "failed")

    name = fields.Char(string="Number", readonly=True, copy=False)
    move_id = fields.Many2one("account.move", string="Bill", required=True, ondelete="restrict", index=True, domain=[("move_type", "=", "in_invoice"), ("state", "=", "posted")])
    partner_id = fields.Many2one(related="move_id.commercial_partner_id", string="Supplier", store=True)
    company_id = fields.Many2one(related="move_id.company_id", store=True)
    currency_id = fields.Many2one(related="move_id.currency_id")
    bill_number = fields.Char(related="move_id.ref")
    due_on = fields.Date(related="move_id.invoice_date_due", string="Bill Due On", store=True)
    amount = fields.Monetary(required=True, tracking=True)
    date = fields.Date(string="Pay On", required=True, tracking=True, index=True)
    mode = fields.Selection(MODES, compute="_compute_mode", store=True, readonly=False, required=True, precompute=True, tracking=True)
    bank_id = fields.Many2one("res.partner.bank", string="Supplier's Account", compute="_compute_mode", store=True, readonly=False, precompute=True, domain="[('partner_id', '=', partner_id)]")
    upi_id = fields.Char(string="UPI ID", compute="_compute_mode", store=True, readonly=False, precompute=True)
    journal_id = fields.Many2one(
        "account.journal", string="Pay From", domain="[('type', 'in', ('bank', 'cash', 'credit')), ('company_id', '=', company_id)]", compute="_compute_journal_id", store=True, readonly=False
    )
    state = fields.Selection(
        [("planned", "Planned"), ("approved", "Approved"), ("processing", "On Its Way"), ("paid", "Paid"), ("failed", "Failed"), ("cancelled", "Cancelled")],
        default="planned", required=True, readonly=True, copy=False, tracking=True,
    )
    approved_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    reference = fields.Char(string="UTR or Reference", copy=False, tracking=True)
    payment_id = fields.Many2one("account.payment", string="Journal Payment", readonly=True, copy=False)
    gateway = fields.Char(readonly=True, copy=False)
    gateway_id = fields.Char(string="Gateway ID", readonly=True, copy=False, index=True)
    attempt = fields.Integer(default=1, readonly=True, copy=False)
    error = fields.Char(readonly=True, copy=False)
    paid_on = fields.Date(readonly=True, copy=False)

    _amount_positive = models.Constraint("CHECK(amount > 0)", "The amount must be above zero.")

    @api.depends("move_id")
    def _compute_mode(self):
        for payment in self:
            partner = payment.move_id.commercial_partner_id
            payment.mode = partner.care_payment_mode or "neft"
            payment.upi_id = partner.care_upi_id
            payment.bank_id = payment.move_id.partner_bank_id or partner.bank_ids[:1]

    @api.depends("company_id")
    def _compute_journal_id(self):
        for payment in self:
            company = payment.company_id
            payment.journal_id = company.care_payment_journal_id or self.env["account.journal"].search([("type", "=", "bank"), ("company_id", "=", company.id)], limit=1)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals["name"] = self.env["ir.sequence"].sudo().next_by_code("care.vendor.payment")
            if not self.env.su:
                for field in ("state", "approved_by_id", "payment_id", "gateway_id", "paid_on"):
                    vals.pop(field, None)
        payments = super().create(vals_list)
        for payment in payments:
            payment.partner_id._care_supplier_notice(payment, "planned")
        return payments

    LOCKED = {"move_id", "amount", "date", "mode", "bank_id", "upi_id", "journal_id"}

    def write(self, vals):
        if not self.env.su:
            if set(vals) & {"state", "approved_by_id", "payment_id", "gateway_id", "paid_on", "attempt"}:
                raise AccessError(self.env._("Use the buttons to move a payment on."))
            # What was approved is what gets paid
            if set(vals) & self.LOCKED and any(payment.state not in ("planned", "failed") for payment in self):
                raise UserError(self.env._("Withdraw the approval before changing the payment."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_unused(self):
        if any(payment.state not in ("planned", "cancelled") for payment in self):
            raise UserError(self.env._("Only planned or cancelled payments can be deleted."))

    @api.constrains("amount", "move_id", "state")
    def _check_amount(self):
        for payment in self.filtered(lambda payment: payment.state in ("planned", "approved")):
            open_payments = payment.move_id.care_payment_ids.filtered(lambda other: other.state in self.OPEN_STATES)
            if payment.currency_id.compare_amounts(sum(open_payments.mapped("amount")), payment.move_id.amount_residual) > 0:
                raise ValidationError(self.env._("More is planned for %s than is still owed.", payment.move_id.name))

    # === STEPS ===
    def _missing(self):
        """What is missing to pay this, or nothing."""
        self.ensure_one()
        _ = self.env._
        if not self.journal_id:
            return _("choose the account to pay from")
        if self.mode == "upi" and not self.upi_id:
            return _("the supplier's UPI ID is missing")
        if self.mode in ("neft", "rtgs", "imps", "wire"):
            if not self.bank_id:
                return _("the supplier's bank account is missing")
            if self.mode != "wire" and not self.bank_id._care_ifsc():
                return _("the IFSC of the supplier's bank account is missing")
        if self.mode == "rtgs" and self.amount < RTGS_MINIMUM:
            return _("RTGS starts at %s, use NEFT or IMPS", f"{RTGS_MINIMUM:,}")
        return False

    def _check_ready(self):
        problems = [f"{payment.name}: {missing}" for payment in self if (missing := payment._missing())]
        if problems:
            raise UserError("\n".join(problems))

    def action_approve(self):
        if not self.env.user.has_group("account.group_account_manager"):
            raise AccessError(self.env._("Only an accounting administrator can approve payments."))
        payments = self.filtered(lambda payment: payment.state in ("planned", "failed"))
        payments._check_ready()
        payments.sudo().write({"state": "approved", "approved_by_id": self.env.uid, "error": False})

    def action_withdraw(self):
        self.check_access("write")
        self.filtered(lambda payment: payment.state == "approved").sudo().write({"state": "planned", "approved_by_id": False})

    def action_cancel(self):
        self.check_access("write")
        if any(payment.state in ("processing", "paid") for payment in self):
            raise UserError(self.env._("A payment that is made or on its way can't be cancelled."))
        self.sudo().state = "cancelled"

    def action_pay(self):
        """Pay approved payments now, without waiting for their day."""
        self.check_access("write")
        if any(payment.state != "approved" for payment in self):
            raise UserError(self.env._("Only approved payments can be paid."))
        self.sudo()._pay()

    def _pay(self):
        for payment in self:
            # Someone else, or the scheduled job, may be paying it right now
            if not payment.try_lock_for_update():
                continue
            payment.invalidate_recordset()
            if payment.state != "approved":
                continue
            if payment.currency_id.compare_amounts(payment.amount, payment.move_id.amount_residual) > 0:
                payment._fail(self.env._("Less is owed on the bill than this payment, so it may already have been paid"))
                continue
            gateway = payment.company_id.care_payout_gateway or "manual"
            by_bank = payment.mode in ("neft", "rtgs", "imps", "upi")
            payment.write({"state": "processing", "gateway": gateway if by_bank else "manual", "error": False})
            payment._send()

    def _send(self):
        """
        Hand the payment to the gateway. When its answer is lost the payment stays on its way, and is sent again with the
        same key, which the gateway pays only once.
        """
        try:
            result = GATEWAYS[self.gateway](self.company_id).send(self)
        except PayoutRefused as error:
            self._fail(str(error))
        except PayoutUnknown as error:
            self.error = self.env._("No answer yet: %s", error)
        else:
            self._apply(result)

    def _idempotency_key(self):
        uuid = self.env["ir.config_parameter"].sudo().get_param("database.uuid")
        return f"{uuid}-{self.id}-{self.attempt}"

    def _gateway_reference(self):
        """Names this attempt, so late news about an earlier one isn't taken for it."""
        return f"{self.name}-{self.attempt}"

    def _apply(self, result):
        """Take over what the gateway says: {"state": "processing" | "paid" | "failed", "id", "reference", "error"}."""
        if self.state == "paid" and result["state"] == "failed":
            return self._reversed(result.get("error"))
        if self.state != "processing":
            return None
        if result.get("id"):
            self.gateway_id = result["id"]
        if result["state"] == "paid":
            self._paid(result.get("reference"))
        elif result["state"] == "failed":
            self._fail(result.get("error") or self.env._("The bank refused the payment"))
        else:
            self.error = False
        return None

    def _fail(self, error):
        # A new attempt gets a new key, so it isn't answered with this failure
        self.write({"state": "failed", "error": error, "attempt": self.attempt + 1, "gateway_id": False})
        self.message_post(body=self.env._("The payment failed: %s", error))
        self.partner_id._care_supplier_notice(self, "delayed")

    def _reversed(self, error):
        """The bank sent the money back after it was reported as paid."""
        self.payment_id.action_draft()
        self.payment_id.action_cancel()
        self.payment_id = False
        self._fail(error or self.env._("The bank returned the money"))

    def _paid(self, reference):
        self.ensure_one()
        today = fields.Date.context_today(self)
        label = dict(self._fields["mode"].selection)[self.mode]
        vals = {"amount": self.amount, "journal_id": self.journal_id.id, "payment_date": today, "payment_difference_handling": "open"}
        if self.bank_id:
            vals["partner_bank_id"] = self.bank_id.id
        register = self.env["account.payment.register"].with_context(active_model="account.move", active_ids=self.move_id.ids).create(vals)
        payment = register._create_payments().sudo()  # it comes back without our rights
        payment.write({"memo": f"{self.move_id.ref or self.move_id.name}, {label} #{reference or self.name}", "bank_reference": reference})
        self.write({"state": "paid", "reference": reference, "payment_id": payment.id, "paid_on": today, "error": False})
        self.partner_id._care_supplier_notice(self, "paid")

    def action_mark_paid(self):
        """For payments made on the bank's website, by cheque or in cash."""
        self.check_access("write")
        for payment in self:
            if payment.state != "processing" or payment.gateway != "manual":
                raise UserError(self.env._("Only payments you make yourself can be marked as paid."))
            if payment.mode != "cash" and not payment.reference:
                raise UserError(self.env._("Enter the UTR, cheque or transaction number of %s first.", payment.name))
            payment.sudo()._paid(payment.reference)

    def action_mark_failed(self):
        self.check_access("write")
        for payment in self.filtered(lambda payment: payment.state == "processing" and payment.gateway == "manual"):
            payment.sudo()._fail(self.env._("The bank didn't make the payment"))

    def action_refresh(self):
        self.check_access("read")
        self.sudo()._refresh()

    def _refresh(self):
        for payment in self.filtered(lambda payment: payment.state == "processing" and payment.gateway not in (False, "manual")):
            if not payment.gateway_id:
                payment._send()
                continue
            try:
                payment._apply(GATEWAYS[payment.gateway](payment.company_id).status(payment))
            except (PayoutUnknown, PayoutRefused) as error:
                payment.error = str(error)

    @api.model
    def _run_schedule(self):
        """Each hour: pay what is approved and due, and ask about payments on their way."""
        self = self.sudo()  # noqa: PLW0642
        due = self.search([("state", "=", "approved"), ("date", "<=", fields.Date.context_today(self))])
        for payment in due + self.search([("state", "=", "processing"), ("gateway", "not in", (False, "manual"))]):
            try:
                with self.env.cr.savepoint():
                    if payment.state == "approved":
                        payment._pay()
                    else:
                        payment._refresh()
            except Exception:
                _logger.exception("Supplier payment %s couldn't be processed", payment.id)
            self.env["ir.cron"]._commit_progress(1)  # keep each payment, whatever happens to the next

    def action_bank_file(self):
        """A spreadsheet for the bank's bulk upload page. Banks differ in their columns, so check it against yours."""
        payments = self.filtered(lambda payment: payment.state in ("approved", "processing") and payment.mode in ("neft", "rtgs", "imps"))
        if not payments:
            raise UserError(self.env._("Choose approved NEFT, RTGS or IMPS payments."))
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Reference", "Mode", "Amount", "Beneficiary", "Account Number", "IFSC", "Email", "Remarks"])
        for payment in payments:
            row = [
                payment.name, payment.mode.upper(), f"{payment.amount:.2f}", payment.bank_id.acc_holder_name or payment.partner_id.name,
                payment.bank_id.sanitized_acc_number, payment.bank_id._care_ifsc(), payment.partner_id.email or "", payment.bill_number or payment.move_id.name,
            ]
            # A supplier's name can't become a formula in the spreadsheet
            writer.writerow([f"'{value}" if value and value[0] in "=+-@" else value for value in row])
        attachment = self.env["ir.attachment"].create({"name": f"supplier-payments-{fields.Date.today()}.csv", "datas": base64.b64encode(output.getvalue().encode()), "mimetype": "text/csv"})
        return {"type": "ir.actions.act_url", "url": f"/web/content/{attachment.id}?download=true", "target": "self"}
