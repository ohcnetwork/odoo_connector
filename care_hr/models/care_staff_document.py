from datetime import timedelta

from odoo import api, fields, models


class CareStaffDocument(models.Model):
    _name = "care.staff.document"
    _description = "Staff File Entry"
    _order = "employee_id, kind, date desc"

    employee_id = fields.Many2one("hr.employee", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="employee_id.company_id", store=True)
    kind = fields.Selection(
        [
            ("registration", "Registration or Licence"), ("identity", "Identity (Aadhaar, PAN, Passport)"), ("education", "Education"),
            ("employment", "Previous Employment"), ("privilege", "Credentials and Privileges"), ("health", "Health Record or Vaccination"),
            ("incident", "Workplace Incident"), ("disciplinary", "Disciplinary Action"), ("other", "Other"),
        ],
        string="Type", required=True, default="registration",
    )
    name = fields.Char(string="Description", required=True, help="For example Nursing Council Registration or HPR ID.")
    number = fields.Char()
    issued_by = fields.Char()
    date = fields.Date(string="Issued On")
    expires_on = fields.Date(index=True)
    file = fields.Binary(attachment=True)
    file_name = fields.Char()
    note = fields.Text()
    reminded_for = fields.Date(readonly=True, copy=False)

    @api.model
    def _remind_expiring(self, days=30):
        """Tell the person and their manager once, a month before something runs out."""
        until = fields.Date.context_today(self) + timedelta(days=days)
        for document in self.search([("expires_on", "!=", False), ("expires_on", "<=", until), ("employee_id.active", "=", True)]):
            if document.reminded_for != document.expires_on:
                line = f"{document.employee_id.name}: {document.name}, {document.expires_on:%d %b %Y}"
                (document.employee_id | document.employee_id.parent_id)._care_notify(self.env._("A staff document is about to expire"), [line])
                document.reminded_for = document.expires_on


class CareStaffFamily(models.Model):
    _name = "care.staff.family"
    _description = "Family Member"

    employee_id = fields.Many2one("hr.employee", required=True, ondelete="cascade", index=True)
    name = fields.Char(required=True)
    relation = fields.Selection([("spouse", "Spouse"), ("child", "Child"), ("parent", "Parent"), ("other", "Other")], required=True)
    birthday = fields.Date(string="Date of Birth")
    phone = fields.Char()
    is_nominee = fields.Boolean(string="Nominee", help="For PF and gratuity.")
