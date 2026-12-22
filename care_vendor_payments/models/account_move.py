from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    care_bill_problems = fields.Text(string="Bill Checks", compute="_compute_care_bill_problems")
    care_approved_by_id = fields.Many2one("res.users", string="Approved By", readonly=True, copy=False, tracking=True)
    care_approved_amount = fields.Monetary(readonly=True, copy=False)
    care_payment_ids = fields.One2many("care.vendor.payment", "move_id", string="Planned Payments")

    @api.depends("ref", "invoice_date", "partner_id", "amount_total", "invoice_line_ids.quantity", "care_approved_by_id", "state")
    def _compute_care_bill_problems(self):
        for move in self:
            open_bill = move.move_type == "in_invoice" and move.state == "draft"
            problems = self.env["care.bill.rule"]._problems(move) if open_bill and move.partner_id else []
            move.care_bill_problems = "\n".join(message for _rule, message in problems) or False

    def _post(self, soft=True):
        for move in self.filtered(lambda move: move.move_type == "in_invoice"):
            blocking = [message for rule, message in self.env["care.bill.rule"]._problems(move) if rule.action == "block"]
            if blocking:
                raise UserError(self.env._("This bill can't be posted yet:\n%s", "\n".join(blocking)))
        posted = super()._post(soft)
        for move in posted.filtered(lambda move: move.move_type == "in_invoice"):
            move.partner_id._care_supplier_notice(move, "accepted")
            if move.company_id.care_auto_schedule:
                move._care_schedule()
        return posted

    @api.model
    def _care_check_approval_fields(self, vals):
        if not self.env.su and {"care_approved_by_id", "care_approved_amount"} & set(vals):
            raise AccessError(self.env._("Use the button to approve a bill."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._care_check_approval_fields(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._care_check_approval_fields(vals)
        return super().write(vals)

    def action_care_approve(self):
        if not self.env.user.has_group("account.group_account_manager"):
            raise AccessError(self.env._("Only an accounting administrator can approve bills."))
        self.check_access("write")
        for move in self:
            move.sudo().write({"care_approved_by_id": self.env.uid, "care_approved_amount": move.amount_total})

    def _care_schedule(self):
        """Plan the payment of what isn't planned yet."""
        payments = self.env["care.vendor.payment"]
        for move in self:
            planned = sum(move.care_payment_ids.filtered(lambda payment: payment.state in payment.OPEN_STATES).mapped("amount"))
            amount = move.amount_residual - planned
            if move.currency_id.compare_amounts(amount, 0) > 0:
                payments += payments.sudo().create({"move_id": move.id, "amount": amount, "date": move.partner_id._care_payment_date(move)})
        return payments

    def action_care_schedule(self):
        self.check_access("write")
        if any(move.move_type != "in_invoice" or move.state != "posted" for move in self):
            raise UserError(self.env._("Only posted supplier bills can be scheduled."))
        payments = self._care_schedule()
        if not payments:
            raise UserError(self.env._("The whole bill is already paid or planned."))
        return {"type": "ir.actions.act_window", "name": self.env._("Planned Payments"), "res_model": "care.vendor.payment", "view_mode": "list,form", "domain": [("id", "in", payments.ids)]}

    def button_draft(self):
        busy = self.sudo().care_payment_ids.filtered(lambda payment: payment.state == "processing")
        if busy:
            raise UserError(self.env._("A payment for this bill is on its way. Wait for it to finish."))
        result = super().button_draft()
        self.sudo().care_payment_ids.filtered(lambda payment: payment.state in ("planned", "approved", "failed")).write({"state": "cancelled"})
        return result
