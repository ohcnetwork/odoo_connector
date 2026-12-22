from odoo import fields, models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    commission_user_id = fields.Many2one(
        "res.users",
        string="Commission Salesperson",
        copy=True,
        tracking=True,
        context={"active_test": False},
        help="Who earns commission on this line. If empty, the invoice's salesperson does.",
    )
