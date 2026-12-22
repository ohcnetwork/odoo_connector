from odoo import api, fields, models


class CareBillRule(models.Model):
    _name = "care.bill.rule"
    _description = "Supplier Bill Rule"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", help="Empty means every company.")
    check = fields.Selection(
        [
            ("number", "Has the supplier's bill number"),
            ("duplicate", "Bill number isn't used twice"),
            ("future", "Bill date isn't in the future"),
            ("old", "Bill isn't older than"),
            ("gstin", "Supplier has a GSTIN"),
            ("order", "Belongs to a purchase order in Care"),
            ("quantity", "Billed quantity is within the order"),
            ("approval", "Approved when above an amount"),
        ],
        required=True,
    )
    action = fields.Selection([("block", "Block posting"), ("warn", "Only warn")], string="When Broken", required=True, default="block")
    tolerance = fields.Float(string="Allowed Over (%)", help="How much more than ordered may be billed.")
    days = fields.Integer(string="Days", default=180)
    amount = fields.Float(string="Above Amount", help="In the company's currency.")
    partner_ids = fields.Many2many("res.partner", string="Only for Suppliers", help="Empty means every supplier.")

    @api.model
    def _problems(self, move):
        """[(rule, what is wrong)] for a supplier bill."""
        rules = self.sudo().search([("company_id", "in", [False, move.company_id.id])])
        problems = []
        for rule in rules:
            if rule.partner_ids and move.commercial_partner_id not in rule.partner_ids.commercial_partner_id:
                continue
            if message := getattr(rule, f"_check_{rule.check}")(move):
                problems.append((rule, message))
        return problems

    def _check_number(self, move):
        return not move.ref and self.env._("The supplier's bill number is missing")

    def _check_duplicate(self, move):
        if not move.ref:
            return False
        other = self.env["account.move"].sudo().search(
            [
                ("id", "!=", move._origin.id), ("move_type", "=", "in_invoice"), ("state", "!=", "cancel"), ("company_id", "=", move.company_id.id),
                ("commercial_partner_id", "=", move.commercial_partner_id.id), ("ref", "=ilike", move.ref.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")),
            ],
            limit=1,
        )
        return other and self.env._("Bill number %(number)s was already entered (%(bill)s)", number=move.ref, bill=other.display_name)

    def _check_future(self, move):
        return move.invoice_date and move.invoice_date > fields.Date.context_today(self) and self.env._("The bill date is in the future")

    def _check_old(self, move):
        age = move.invoice_date and (fields.Date.context_today(self) - move.invoice_date).days
        return age and age > self.days and self.env._("The bill is %(age)s days old", age=age)

    def _check_gstin(self, move):
        return not move.commercial_partner_id.vat and self.env._("The supplier has no GSTIN")

    def _check_order(self, move):
        lines = move.invoice_line_ids.filtered(lambda line: line.display_type == "product" and not line.x_order_reference)
        return lines and self.env._("Not on a purchase order: %s", ", ".join(name or "" for name in lines.mapped("product_id.display_name") or lines.mapped("name")))

    def _check_quantity(self, move):
        """What was billed on earlier bills of the same order counts too."""
        over = []
        for line in move.invoice_line_ids.filtered(lambda line: line.x_order_reference and line.x_ordered_qty):
            domain = [
                ("x_order_reference", "=", line.x_order_reference), ("product_id", "=", line.product_id.id), ("id", "not in", move.invoice_line_ids._origin.ids),
                ("move_id.move_type", "=", "in_invoice"), ("parent_state", "=", "posted"), ("company_id", "=", move.company_id.id),
            ]
            same = move.invoice_line_ids.filtered(lambda other, line=line: other.product_id == line.product_id and other.x_order_reference == line.x_order_reference)
            billed = sum(same.mapped("quantity")) + sum(self.env["account.move.line"].sudo().search(domain).mapped("quantity"))
            if line == same[0] and billed > line.x_ordered_qty * (1 + self.tolerance / 100) + 0.0001:
                over.append(self.env._("%(product)s: %(billed)g billed, %(ordered)g ordered", product=line.product_id.display_name, billed=billed, ordered=line.x_ordered_qty))
        return ", ".join(over)

    def _check_approval(self, move):
        above = abs(move.amount_total_signed) > self.amount
        approved = move.care_approved_by_id and move.currency_id.compare_amounts(move.care_approved_amount, move.amount_total) == 0
        return above and not approved and self.env._("Needs approval, as it is above %s", f"{self.amount:,.2f}")
