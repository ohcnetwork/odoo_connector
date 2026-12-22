from odoo import fields, models


class HrDepartment(models.Model):
    _inherit = "hr.department"

    x_care_id = fields.Char(string="Care ID", index=True, copy=False)
