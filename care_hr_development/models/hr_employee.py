from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    def _care_self_service(self):
        now = fields.Datetime.now()
        registrations = self.env["event.registration"].sudo().search(
            [("care_employee_id", "=", self.id), ("care_course_id", "!=", False), ("state", "in", ("open", "done"))]
        )
        forms = registrations.mapped("care_test_id") | registrations.mapped("care_feedback_id")
        appraisal = self.env["care.appraisal"].sudo().search([("employee_id", "=", self.id), ("state", "in", ("done", "acknowledged"))], limit=1)
        return {
            **super()._care_self_service(),
            "trainings": [
                {
                    "id": registration.id,
                    "name": registration.event_id.name,
                    "start": f"{registration.event_id.date_begin.isoformat()}Z",
                    "end": f"{registration.event_id.date_end.isoformat()}Z",
                    "trainer": registration.event_id.care_trainer_id.name or registration.event_id.care_external_trainer or None,
                    "mode": registration.event_id.care_mode or None,
                }
                for registration in registrations.filtered(lambda registration: registration.event_id.date_end > now)
            ],
            "forms": [
                {"title": form.survey_id.title, "url": f"{self.get_base_url()}{form.get_start_url()}"}
                for form in forms.filtered(lambda form: form.state != "done")
            ],
            "appraisal": {"period_end": str(appraisal.date_to), "score": round(appraisal.score, 2)} if appraisal else None,
        }
