from odoo import fields, models


class CareTrainingReport(models.Model):
    """One line per person and session, for reports by course type, period, department and attendance."""

    _name = "care.training.report"
    _description = "Training Report"
    _auto = False
    _order = "date desc"

    date = fields.Date(readonly=True)
    event_id = fields.Many2one("event.event", string="Session", readonly=True)
    course_id = fields.Many2one("care.training.course", string="Course", readonly=True)
    kind = fields.Selection(
        [("induction", "Induction"), ("job", "Job Skills"), ("safety", "Safety"), ("quality", "Quality"), ("professional", "Professional Development")],
        string="Type", readonly=True,
    )
    trainer_id = fields.Many2one("hr.employee", string="Trainer", readonly=True)
    employee_id = fields.Many2one("hr.employee", readonly=True)
    department_id = fields.Many2one("hr.department", readonly=True)
    company_id = fields.Many2one("res.company", readonly=True)
    invited = fields.Integer(readonly=True)
    attended = fields.Integer(readonly=True)
    attendance_rate = fields.Float(string="Attendance (%)", readonly=True, aggregator="avg")
    hours = fields.Float(string="Training Hours", readonly=True)
    test_score = fields.Float(string="Test (%)", readonly=True, aggregator="avg")
    feedback_score = fields.Float(string="Feedback (%)", readonly=True, aggregator="avg")

    @property
    def _table_query(self):
        return """
            SELECT r.id, e.date_begin::date AS date, r.event_id, c.id AS course_id, c.kind, e.care_trainer_id AS trainer_id,
                   r.care_employee_id AS employee_id, v.department_id, e.company_id,
                   1 AS invited,
                   CASE WHEN r.state = 'done' THEN 1 ELSE 0 END AS attended,
                   CASE WHEN e.date_begin > now() AT TIME ZONE 'UTC' THEN NULL WHEN r.state = 'done' THEN 100.0 ELSE 0.0 END AS attendance_rate,
                   CASE WHEN r.state = 'done' THEN EXTRACT(EPOCH FROM e.date_end - e.date_begin) / 3600 ELSE 0 END AS hours,
                   CASE WHEN r.care_test_state IN ('passed', 'failed') THEN r.care_test_score END AS test_score,
                   NULLIF(r.care_feedback_score, 0) AS feedback_score
              FROM event_registration r
              JOIN event_event e ON e.id = r.event_id
              JOIN care_training_course c ON c.id = e.care_course_id
              JOIN hr_employee emp ON emp.id = r.care_employee_id
         LEFT JOIN hr_version v ON v.id = emp.current_version_id
             WHERE r.state != 'cancel' AND r.active
        """
