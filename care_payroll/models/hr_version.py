from odoo import api, fields, models


class HrVersion(models.Model):
    _inherit = "hr.version"

    care_basic_percent = fields.Float(
        string="Basic (% of wage)", default=50, tracking=True, groups="hr.group_hr_manager",
        help="Basic pay with dearness allowance. PF is worked out on it.",
    )
    care_hra_percent = fields.Float(string="HRA (% of basic)", default=40, tracking=True, groups="hr.group_hr_manager")
    care_pf = fields.Boolean(string="Provident Fund", default=True, tracking=True, groups="hr.group_hr_manager")
    care_esi = fields.Boolean(
        string="ESI", default=True, tracking=True, groups="hr.group_hr_manager",
        help="Deducted only while the monthly wage is within the ESI ceiling.",
    )
    care_professional_tax = fields.Monetary(
        string="Professional Tax", tracking=True, groups="hr.group_hr_manager", help="Per month, by your state's slabs."
    )
    care_tds = fields.Monetary(
        string="TDS", tracking=True, groups="hr.group_hr_manager", help="Income tax to deduct each month."
    )

    @api.model
    def _get_whitelist_fields_from_template(self):
        return super()._get_whitelist_fields_from_template() + [
            "care_basic_percent", "care_hra_percent", "care_pf", "care_esi", "care_professional_tax", "care_tds",
        ]
