from collections import defaultdict
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain


def shift_times(shift_type, day, tz):
    """Start and end of a shift in UTC, without a timezone, the way Odoo stores them."""
    midnight = datetime.combine(day, time.min)
    start = midnight + timedelta(hours=shift_type.start_hour)
    end = midnight + timedelta(hours=shift_type.end_hour, days=shift_type.end_hour <= shift_type.start_hour)
    zone = pytz.timezone(tz)
    return tuple(zone.localize(moment).astimezone(pytz.utc).replace(tzinfo=None) for moment in (start, end))


class CareShift(models.Model):
    _name = "care.shift"
    _description = "Shift"
    _inherit = ["mail.thread"]
    _order = "start, department_id, employee_id"

    employee_id = fields.Many2one("hr.employee", index=True, tracking=True, help="Empty means nobody has the shift yet.")
    user_id = fields.Many2one(related="employee_id.user_id", store=True, index=True)
    department_id = fields.Many2one(
        "hr.department", required=True, index=True, compute="_compute_department_id", store=True, readonly=False, precompute=True
    )
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    job_id = fields.Many2one("hr.job", string="Job Position")
    skill_id = fields.Many2one("hr.skill", string="Skill")
    shift_type_id = fields.Many2one("care.shift.type", string="Shift", required=True, tracking=True)
    date = fields.Date(required=True, index=True, tracking=True)
    start = fields.Datetime(compute="_compute_times", store=True, precompute=True)
    end = fields.Datetime(compute="_compute_times", store=True, precompute=True)
    hours = fields.Float(string="Planned Hours", compute="_compute_times", store=True, precompute=True)
    is_night = fields.Boolean(related="shift_type_id.is_night", store=True)
    is_overtime = fields.Boolean(string="Extra Shift", help="On top of the normal roster.")
    color = fields.Integer(related="shift_type_id.color")
    state = fields.Selection([("draft", "Draft"), ("published", "Published")], default="draft", required=True, tracking=True)
    note = fields.Char(help="For example the ward, an event or a tour.")
    problem = fields.Char(string="Rules Broken", compute="_compute_problem")
    blocked = fields.Boolean(compute="_compute_problem")
    actual_hours = fields.Float(compute="_compute_actual")
    attendance = fields.Selection(
        [("upcoming", "Upcoming"), ("present", "Present"), ("late", "Late"), ("absent", "Absent"), ("leave", "On Leave")],
        compute="_compute_actual",
    )

    @api.depends("employee_id")
    def _compute_department_id(self):
        for shift in self:
            shift.department_id = shift.department_id or shift.employee_id.department_id

    @api.depends("employee_id", "shift_type_id", "date")
    def _compute_display_name(self):
        for shift in self:
            shift.display_name = f"{shift.shift_type_id.code or ''} {shift.employee_id.name or self.env._('Open shift')}".strip()

    def _tz(self):
        return self.department_id.company_id.resource_calendar_id.tz or self.company_id.resource_calendar_id.tz or "UTC"

    @api.depends("shift_type_id.start_hour", "shift_type_id.end_hour", "shift_type_id.hours", "date")
    def _compute_times(self):
        for shift in self:
            if shift.shift_type_id and shift.date:
                shift.start, shift.end = shift_times(shift.shift_type_id, shift.date, shift._tz())
            else:
                shift.start = shift.end = False
            shift.hours = shift.shift_type_id.hours

    def _slot(self):
        return (self.date, self.start, self.end, self.hours, self.is_night)

    @api.model
    def _slots_by_employee(self, employees, date_from, date_to):
        """Everything the rules look at: the period, with the weeks around it."""
        slots = defaultdict(list)
        shifts = self.sudo().search(
            [("employee_id", "in", employees.ids), ("date", ">=", date_from - timedelta(days=14)), ("date", "<=", date_to + timedelta(days=14))]
        )
        for shift in shifts:
            slots[shift.employee_id.id].append((shift.id, shift._slot()))
        return slots

    @api.model
    def _leave_by_employee(self, employees, date_from, date_to):
        """
        Approved leave as [(start, end)] per employee. Leave is stored by office hours, so a day off is widened to the
        whole day: nobody should start a night shift on it.
        """
        leaves = defaultdict(list)
        domain = [
            ("employee_id", "in", employees.ids), ("state", "=", "validate"),
            ("date_from", "<=", datetime.combine(date_to + timedelta(days=2), time.min)),
            ("date_to", ">=", datetime.combine(date_from - timedelta(days=1), time.min)),
        ]
        for leave in self.env["hr.leave"].sudo().search(domain):
            start, end = leave.date_from, leave.date_to
            if leave.leave_type_request_unit == "day" or not (leave.request_unit_half or leave.request_unit_hours):
                zone = pytz.timezone(leave.employee_id.company_id.resource_calendar_id.tz or "UTC")
                days = (leave.request_date_from, leave.request_date_to + timedelta(days=1))
                start, end = (zone.localize(datetime.combine(day, time.min)).astimezone(pytz.utc).replace(tzinfo=None) for day in days)
            leaves[leave.employee_id.id].append((start, end))
        return leaves

    @api.depends("employee_id", "start", "end", "hours", "is_night", "department_id")
    def _compute_problem(self):
        self.problem, self.blocked = False, False
        assigned = self.filtered(lambda shift: shift.employee_id and shift.start)
        if not assigned:
            return
        first, last = min(assigned.mapped("date")), max(assigned.mapped("date"))
        slots = self._slots_by_employee(assigned.employee_id, first, last)
        leaves = self._leave_by_employee(assigned.employee_id, first, last)
        rules = {department: self.env["care.duty.rule"]._for(department, department.company_id or self.env.company) for department in assigned.department_id}
        for shift in assigned:
            rule, employee_id = rules[shift.department_id], shift.employee_id._origin.id or shift.employee_id.id
            others = [slot for shift_id, slot in slots[employee_id] if shift_id != shift._origin.id]
            problems = rule._problems(shift._slot(), others)
            on_leave = any(start < shift.end and shift.start < end for start, end in leaves[employee_id])
            if on_leave:
                problems.insert(0, self.env._("On approved leave"))
            shift.problem = ", ".join(problems) or False
            shift.blocked = bool(problems) and (on_leave or rule.enforce == "block")

    @api.constrains("employee_id", "start", "end")
    def _check_overlap(self):
        for shift in self.filtered("employee_id"):
            overlap = self.sudo().search(
                [("id", "!=", shift.id), ("employee_id", "=", shift.employee_id.id), ("start", "<", shift.end), ("end", ">", shift.start)], limit=1
            )
            if overlap:
                raise ValidationError(
                    self.env._(
                        "%(employee)s already has a %(shift)s shift on %(date)s.",
                        employee=shift.employee_id.name, shift=overlap.shift_type_id.name, date=overlap.date,
                    )
                )

    def _compute_actual(self):
        now = fields.Datetime.now()
        assigned = self.filtered("employee_id")
        attendances = defaultdict(list)
        if assigned:
            domain = Domain("employee_id", "in", assigned.employee_id.ids) & Domain("check_in", "<", max(assigned.mapped("end")))
            domain &= Domain("check_out", "=", False) | Domain("check_out", ">", min(assigned.mapped("start")))
            for attendance in self.env["hr.attendance"].sudo().search(domain):
                attendances[attendance.employee_id].append((attendance.check_in, attendance.check_out or now))
        leaves = self._leave_by_employee(assigned.employee_id, min(assigned.mapped("date")), max(assigned.mapped("date"))) if assigned else {}
        for shift in self:
            # Someone coming in early or staying on still worked this shift, so look an hour around it
            around = timedelta(hours=1)
            worked = [
                (max(check_in, shift.start - around), min(check_out, shift.end + around))
                for check_in, check_out in attendances[shift.employee_id]
                if check_in < shift.end and check_out > shift.start
            ]
            shift.actual_hours = sum((end - start).total_seconds() for start, end in worked) / 3600
            if worked:
                late = min(start for start, _end in worked) > shift.start + timedelta(minutes=15)
                shift.attendance = "late" if late else "present"
            elif any(start < shift.end and shift.start < end for start, end in leaves.get(shift.employee_id.id, [])):
                shift.attendance = "leave"
            elif not shift.employee_id:
                shift.attendance = False
            else:
                shift.attendance = "absent" if shift.end < now else "upcoming"

    # === PUBLISHING ===
    def action_publish(self):
        shifts = self.filtered(lambda shift: shift.state == "draft")
        blocked = shifts.filtered("blocked")
        if blocked:
            lines = [f"{shift.employee_id.name}, {shift.date}, {shift.shift_type_id.name}: {shift.problem}" for shift in blocked[:20]]
            raise UserError(self.env._("Fix these shifts before publishing:\n%s", "\n".join(lines)))
        shifts.state = "published"
        for employee, theirs in shifts.filtered("employee_id").grouped("employee_id").items():
            theirs = theirs.sorted("start")
            employee._care_notify(self.env._("Your shifts have been published"), [shift._describe() for shift in theirs])
        return True

    def action_unpublish(self):
        self.state = "draft"

    def _describe(self):
        self.ensure_one()
        zone = pytz.timezone(self._tz())
        start, end = (pytz.utc.localize(moment).astimezone(zone) for moment in (self.start, self.end))
        text = f"{self.date:%a %d %b %Y}: {self.shift_type_id.name}, {start:%H:%M} to {end:%H:%M}, {self.department_id.name}"
        return f"{text} ({self.note})" if self.note else text

    def write(self, vals):
        """A published roster is a promise, so tell the people whose shift changes."""
        watched = {"employee_id", "shift_type_id", "date", "department_id"} & set(vals)
        before = {shift: (shift.employee_id, shift._describe()) for shift in self if watched and shift.state == "published"}
        result = super().write(vals)
        if not self.env.context.get("care_no_shift_notice"):
            for shift, (employee, description) in before.items():
                if description == shift._describe() and employee == shift.employee_id:
                    continue
                if employee and employee != shift.employee_id:
                    employee._care_notify(self.env._("A shift was taken off your roster"), [description])
                    if shift.employee_id:
                        shift.employee_id._care_notify(self.env._("A shift was added to your roster"), [shift._describe()])
                elif shift.employee_id and not employee:
                    shift.employee_id._care_notify(self.env._("A shift was added to your roster"), [shift._describe()])
                elif employee:
                    employee._care_notify(self.env._("Your shift has changed"), [f"{description} -> {shift._describe()}"])
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_only_drafts(self):
        if any(shift.state == "published" for shift in self):
            raise UserError(self.env._("Unpublish the shift before deleting it."))

    def action_request_change(self):
        self.ensure_one()
        if self.sudo().employee_id.user_id != self.env.user:
            raise AccessError(self.env._("You can only ask to change your own shifts."))
        return {
            "type": "ir.actions.act_window", "res_model": "care.shift.swap", "view_mode": "form", "target": "new",
            "name": self.env._("Swap or Change Shift"), "context": {"default_shift_id": self.id},
        }
