from odoo import fields, models


class CareStaffAnnouncement(models.Model):
    _name = "care.staff.announcement"
    _description = "Staff Announcement"
    _order = "published_on desc, id desc"

    name = fields.Char(string="Title", required=True)
    body = fields.Html(string="Message", required=True)
    department_ids = fields.Many2many("hr.department", string="Departments", help="With their sub-departments. Empty means all staff.")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    expires_on = fields.Date(string="Show Until")
    published_on = fields.Datetime(readonly=True, copy=False)
    recipient_count = fields.Integer(string="Sent To", readonly=True, copy=False)

    def action_publish(self):
        for notice in self.filtered(lambda notice: not notice.published_on):
            domain = [("company_id", "=", notice.company_id.id)]
            if notice.department_ids:
                domain.append(("department_id", "child_of", notice.department_ids.ids))
            employees = self.env["hr.employee"].sudo().search(domain)
            employees._care_notify(notice.name, notice.body)
            notice.write({"published_on": fields.Datetime.now(), "recipient_count": len(employees)})
