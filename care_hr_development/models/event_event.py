from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError


class EventEvent(models.Model):
    _inherit = "event.event"

    care_course_id = fields.Many2one("care.training.course", string="Training Course", index=True)
    care_trainer_id = fields.Many2one("hr.employee", string="Trainer")
    care_external_trainer = fields.Char(string="External Trainer")
    care_mode = fields.Selection([("classroom", "Classroom"), ("online", "Online"), ("job", "On the job"), ("workshop", "Workshop")], string="Mode", default="classroom")
    care_reminded = fields.Boolean(readonly=True, copy=False)

    @api.onchange("care_course_id")
    def _onchange_care_course_id(self):
        if self.care_course_id and not self.name:
            self.name = self.care_course_id.name

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("care_course_id"):
                # Staff are told by the training messages, not by the public event ones
                vals["event_mail_ids"] = []
                vals.setdefault("name", self.env["care.training.course"].browse(vals["care_course_id"]).name)
        events = super().create(vals_list)
        events.filtered("care_course_id").event_mail_ids.unlink()
        return events

    def _care_describe(self):
        self.ensure_one()
        start = fields.Datetime.context_timestamp(self.with_context(tz=self.date_tz), self.date_begin)
        course, lines = self.care_course_id, [f"{self.name}: {start:%a %d %b %Y, %H:%M}"]
        trainer = self.care_trainer_id.name or self.care_external_trainer
        mode = dict(self._fields["care_mode"]._description_selection(self.env)).get(self.care_mode)
        lines += [self.env._("Trainer: %s", trainer)] if trainer else []
        lines += [self.env._("Mode: %s", mode)] if mode else []
        lines += [self.env._("Place: %s", self.address_inline)] if self.address_inline else []
        lines += [self.env._("Before you come: %s", course.prerequisites)] if course.prerequisites else []
        return lines

    def action_care_invite_due(self):
        """Book everyone who needs this course, up to the seats there are."""
        self.ensure_one()
        if not self.care_course_id:
            raise UserError(self.env._("Choose the training course first."))
        employees = self.care_course_id._due_employees(self.date_begin.date())
        if self.seats_limited:
            employees = employees[: self.seats_available]
        if not employees:
            raise UserError(self.env._("Nobody is due for this course, or the session is full."))
        self._care_book(employees)

    def _care_book(self, employees):
        booked = self.registration_ids.filtered(lambda registration: registration.state != "cancel").care_employee_id
        self.env["event.registration"].create([{"event_id": self.id, "care_employee_id": employee.id} for employee in employees - booked])

    @api.model
    def _care_remind(self):
        now = fields.Datetime.now()
        sessions = self.search([("care_course_id", "!=", False), ("care_reminded", "=", False), ("date_begin", ">", now), ("date_begin", "<=", now + timedelta(days=2))])
        for session in sessions:
            session.registration_ids.filtered(lambda registration: registration.state == "open").care_employee_id._care_notify(
                self.env._("Training reminder"), session._care_describe()
            )
            session.care_reminded = True
