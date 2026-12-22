from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class CareCommissionPlan(models.Model):
    _name = "care.commission.plan"
    _description = "Commission Plan"
    _order = "date_from desc, id desc"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    date_from = fields.Date(string="From", required=True, default=lambda self: fields.Date.today().replace(month=1, day=1))
    date_to = fields.Date(string="To")
    # Care's doctors are public users in Odoo, so the default "internal users only" domain must not apply
    user_ids = fields.Many2many(
        "res.users", string="People", domain=[], help="Who the plan covers. Leave empty for everyone."
    )
    rule_ids = fields.One2many("care.commission.rule", "plan_id", string="Rates", copy=True)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for plan in self:
            if plan.date_to and plan.date_to < plan.date_from:
                raise ValidationError(_("A commission plan can't end before it starts."))


class CareCommissionRule(models.Model):
    _name = "care.commission.rule"
    _description = "Commission Rate"
    _order = "plan_id, id"

    plan_id = fields.Many2one("care.commission.plan", required=True, ondelete="cascade", index=True)
    product_id = fields.Many2one("product.product")
    categ_id = fields.Many2one("product.category", string="Product Category", help="Includes its subcategories.")
    rate = fields.Float(string="Rate (%)", required=True, digits=(16, 4))

    _rate_range = models.Constraint("CHECK (rate >= 0 AND rate <= 100)", "The rate must be between 0 and 100%.")
