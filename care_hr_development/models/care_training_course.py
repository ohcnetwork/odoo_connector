from dateutil.relativedelta import relativedelta

from odoo import fields, models


class CareTrainingCourse(models.Model):
    _name = "care.training.course"
    _description = "Training Course"
    _order = "name"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    kind = fields.Selection(
        [("induction", "Induction"), ("job", "Job Skills"), ("safety", "Safety"), ("quality", "Quality"), ("professional", "Professional Development")],
        string="Type", required=True, default="job",
    )
    description = fields.Html(string="Topics")
    prerequisites = fields.Char()
    job_ids = fields.Many2many("hr.job", string="For Positions")
    department_ids = fields.Many2many("hr.department", string="For Departments", help="With their sub-departments.")
    for_everyone = fields.Boolean(string="For All Staff")
    valid_months = fields.Integer(string="Repeat After (months)", help="0 means once is enough.")
    test_id = fields.Many2one("survey.survey", string="Test Afterwards")
    feedback_id = fields.Many2one("survey.survey", string="Feedback Form", default=lambda self: self.env.ref("care_hr_development.feedback_survey", raise_if_not_found=False))
    session_ids = fields.One2many("event.event", "care_course_id")
    due_count = fields.Integer(string="Staff Due", compute="_compute_due_count")

    def _compute_due_count(self):
        for course in self:
            course.due_count = len(course._due_employees())

    def _due_employees(self, on=None):
        """
        Who should take the course: it's meant for their job or department, or their last appraisal asks for it. Not those
        who took it and are still covered, or who are already booked.
        """
        self.ensure_one()
        on = on or fields.Date.context_today(self)
        Employee, domain = self.env["hr.employee"].sudo(), [("company_id", "in", self.env.companies.ids)]
        needed = self.env["care.appraisal"].sudo().search([("training_ids", "in", self.ids), ("state", "in", ("done", "acknowledged"))])
        if self.for_everyone:
            employees = Employee.search(domain)
        else:
            employees = Employee
            if self.job_ids:
                employees |= Employee.search([*domain, ("job_id", "in", self.job_ids.ids)])
            if self.department_ids:
                employees |= Employee.search([*domain, ("department_id", "child_of", self.department_ids.ids)])
        registrations = self.env["event.registration"].sudo().search([("care_course_id", "=", self.id), ("state", "in", ("open", "done"))])
        covered = Employee
        for registration in registrations:
            day = registration.event_id.date_end.date()
            valid = not self.valid_months or day + relativedelta(months=self.valid_months) > on
            if registration.state == "done" and valid or registration.state == "open" and day >= fields.Date.context_today(self):
                covered |= registration.care_employee_id
            if registration.state == "done":
                # A need from an appraisal is met by any session after it
                needed = needed.filtered(lambda appraisal: appraisal.employee_id != registration.care_employee_id or appraisal.date_to > day)
        booked = registrations.filtered(lambda registration: registration.state == "open").care_employee_id & covered
        return ((employees - covered) | (needed.employee_id.filtered("active") - booked)).sorted("name")
