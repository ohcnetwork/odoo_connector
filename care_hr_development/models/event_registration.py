from odoo import api, fields, models


class EventRegistration(models.Model):
    _inherit = "event.registration"

    care_employee_id = fields.Many2one("hr.employee", string="Employee", index=True)
    care_course_id = fields.Many2one(related="event_id.care_course_id", store=True)
    care_test_id = fields.Many2one("survey.user_input", string="Test", readonly=True, groups="hr.group_hr_user")
    care_feedback_id = fields.Many2one("survey.user_input", string="Feedback", readonly=True, groups="hr.group_hr_user")
    care_test_score = fields.Float(string="Test (%)", compute="_compute_care_scores", store=True, compute_sudo=True, aggregator="avg")
    care_test_state = fields.Selection([("waiting", "Waiting"), ("passed", "Passed"), ("failed", "Failed")], compute="_compute_care_scores", store=True, compute_sudo=True)
    care_feedback_score = fields.Float(string="Feedback (%)", compute="_compute_care_scores", store=True, compute_sudo=True, aggregator="avg")

    @api.depends("care_test_id.state", "care_test_id.scoring_percentage", "care_test_id.scoring_success", "care_feedback_id.state")
    def _compute_care_scores(self):
        for registration in self:
            test, feedback = registration.care_test_id, registration.care_feedback_id
            registration.care_test_score = test.scoring_percentage
            registration.care_test_state = ("passed" if test.scoring_success else "failed") if test.state == "done" else "waiting" if test else False
            lines = feedback.user_input_line_ids.filtered(lambda line: line.answer_type == "scale" and line.question_id.scale_max)
            scores = [line.value_scale / line.question_id.scale_max * 100 for line in lines] if feedback.state == "done" else []
            registration.care_feedback_score = sum(scores) / len(scores) if scores else 0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("care_employee_id"):
                employee = self.env["hr.employee"].browse(vals["care_employee_id"]).sudo()
                vals.setdefault("name", employee.name)
                vals.setdefault("partner_id", employee.user_id.partner_id.id or employee.work_contact_id.id)
                vals.setdefault("email", employee.work_email)
        registrations = super().create(vals_list)
        for registration in registrations.filtered(lambda registration: registration.care_employee_id and registration.care_course_id):
            if registration.state == "open" and registration.event_id.date_begin > fields.Datetime.now():
                registration.care_employee_id._care_notify(self.env._("You're booked for a training"), registration.event_id._care_describe())
        registrations.filtered(lambda registration: registration.state == "done")._care_attended()
        return registrations

    def write(self, vals):
        newly = self.filtered(lambda registration: registration.state != "done") if vals.get("state") == "done" else self.browse()
        result = super().write(vals)
        newly._care_attended()
        return result

    def _care_attended(self):
        """Put the training on the person's record, and send them the test and the feedback form."""
        for registration in self.sudo().filtered(lambda registration: registration.care_employee_id and registration.care_course_id):
            employee, course, event = registration.care_employee_id, registration.care_course_id, registration.event_id
            line_type = self.env.ref("hr_skills.resume_type_training", raise_if_not_found=False) or self.env["hr.resume.line.type"].sudo().search([], limit=1)
            self.env["hr.resume.line"].sudo().create(
                {
                    "employee_id": employee.id, "name": event.name, "date_start": event.date_begin.date(), "date_end": event.date_end.date(),
                    "line_type_id": line_type.id,
                }
            )
            links = []
            for survey, field in ((course.test_id, "care_test_id"), (course.feedback_id, "care_feedback_id")):
                if survey and not registration[field]:
                    partner = employee.user_id.partner_id or employee.work_contact_id
                    answer = survey._create_answer(user=employee.user_id, partner=partner, email=employee.work_email, check_attempts=False)
                    registration[field] = answer
                    links.append(f"{survey.title}: {registration.get_base_url()}{answer.get_start_url()}")
            if links:
                employee._care_notify(self.env._("Please complete this after your training"), links)
