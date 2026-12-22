from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    care_uan = fields.Char(string="UAN", groups="hr.group_hr_user", copy=False, help="Universal Account Number, for the PF return.")
    care_esi_number = fields.Char(string="ESI Number", groups="hr.group_hr_user", copy=False)

    def _care_self_service(self):
        slips = self.env["hr.payslip"].sudo().search([("employee_id", "=", self.id), ("state", "=", "done")], limit=12, order="date_from desc")
        return {
            **super()._care_self_service(),
            "payslips": [
                {
                    "id": slip.id,
                    "number": slip.number,
                    "date_from": str(slip.date_from),
                    "date_to": str(slip.date_to),
                    "gross": slip.care_gross,
                    "net": slip.care_net,
                }
                for slip in slips
            ],
        }
