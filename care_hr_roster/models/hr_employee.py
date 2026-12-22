from datetime import timedelta

from markupsafe import Markup

from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    def _care_notify(self, subject, body):
        """Tell staff something, by Odoo inbox or email as each has chosen, and by email when they have no user."""
        if isinstance(body, list):
            body = Markup("<ul>%s</ul>") % Markup("").join(Markup("<li>%s</li>") % line for line in body)
        for employee in self.sudo():
            partner = employee.user_id.partner_id or employee.work_contact_id
            if partner:
                partner.message_notify(subject=subject, body=body, partner_ids=partner.ids, email_layout_xmlid="mail.mail_notification_light")

    def _care_self_service(self):
        today = fields.Date.context_today(self)
        shifts = self.env["care.shift"].sudo().search(
            [("employee_id", "=", self.id), ("state", "=", "published"), ("date", ">=", today), ("date", "<=", today + timedelta(days=31))]
        )
        notices = self.env["care.staff.announcement"].sudo().search(
            [
                ("published_on", "!=", False), ("company_id", "=", self.company_id.id),
                "|", ("expires_on", "=", False), ("expires_on", ">=", today),
                "|", ("department_ids", "=", False), ("department_ids", "parent_of", self.department_id.ids),
            ],
            limit=10,
        )
        return {
            **super()._care_self_service(),
            "shifts": [
                {
                    "id": shift.id,
                    "date": str(shift.date),
                    "name": shift.shift_type_id.name,
                    "code": shift.shift_type_id.code,
                    "start": f"{shift.start.isoformat()}Z",
                    "end": f"{shift.end.isoformat()}Z",
                    "department": shift.department_id.name,
                    "note": shift.note or None,
                }
                for shift in shifts
            ],
            "announcements": [
                {"id": notice.id, "title": notice.name, "body": notice.body, "published_on": f"{notice.published_on.isoformat()}Z"}
                for notice in notices
            ],
        }
