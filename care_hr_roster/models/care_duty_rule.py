from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models


class CareDutyRule(models.Model):
    _name = "care.duty.rule"
    _description = "Duty Rule"
    _order = "department_id, id"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    department_id = fields.Many2one("hr.department", help="Empty means every department without a rule of its own.")
    enforce = fields.Selection(
        [("block", "Block publishing"), ("warn", "Only warn")],
        string="When Broken", required=True, default="block",
    )
    min_rest_hours = fields.Float(string="Rest Between Shifts (hours)", default=11)
    max_week_hours = fields.Float(string="Hours in a Week", default=48, help="Monday to Sunday, without overtime.")
    max_overtime_hours = fields.Float(string="Overtime in a Week (hours)", default=0, help="Allowed on top of the weekly hours.")
    max_days_in_row = fields.Integer(string="Days in a Row", default=6)
    max_nights_in_row = fields.Integer(string="Nights in a Row", default=4)
    max_shifts_day = fields.Integer(string="Shifts in a Day", default=1)

    @api.model
    def _for(self, department, company):
        """The department's own rule, else its nearest parent's, else the company's."""
        rules = self.sudo().search([("company_id", "=", company.id)])
        while department:
            if rule := rules.filtered(lambda rule: rule.department_id == department)[:1]:
                return rule
            department = department.sudo().parent_id
        return rules.filtered(lambda rule: not rule.department_id)[:1]

    def _problems(self, slot, others):
        """
        What `slot` would break next to the employee's `others`. Slots are (date, start, end, hours, is_night), so the
        same check serves saved shifts and the ones a generated roster is still trying out.
        """
        _ = self.env._
        problems = []
        day, start, end, hours, is_night = slot
        for _date, other_start, other_end, *_rest in others:
            if other_start < end and start < other_end:
                return [_("Overlaps another shift")]
        if not self:
            return problems
        self.ensure_one()

        rest = min(
            [(start - other[2]).total_seconds() / 3600 for other in others if other[2] <= start]
            + [(other[1] - end).total_seconds() / 3600 for other in others if other[1] >= end],
            default=None,
        )
        same_day = 1 + sum(other[0] == day for other in others)
        if self.max_shifts_day and same_day > self.max_shifts_day:
            problems.append(_("%(count)s shifts on one day", count=same_day))
        # A double shift that the rule allows has no rest inside it
        elif self.min_rest_hours and rest is not None and rest < self.min_rest_hours and same_day == 1:
            problems.append(_("Only %(hours).1f hours of rest", hours=rest))

        monday = day - timedelta(days=day.weekday())
        week = hours + sum(other[3] for other in others if monday <= other[0] <= monday + timedelta(days=6))
        limit = self.max_week_hours + self.max_overtime_hours
        if self.max_week_hours and week > limit:
            problems.append(_("%(hours).1f hours in the week, over the limit of %(limit).1f", hours=week, limit=limit))

        days = defaultdict(bool)
        for other in others:
            days[other[0]] |= other[4]
        days[day] |= is_night
        if self.max_days_in_row and (run := _run_length(day, lambda d: d in days)) > self.max_days_in_row:
            problems.append(_("%(count)s days in a row", count=run))
        if is_night and self.max_nights_in_row:
            run = _run_length(day, lambda d: d in days and days[d])
            if run > self.max_nights_in_row:
                problems.append(_("%(count)s nights in a row", count=run))
        return problems


def _run_length(day, worked):
    length = 1
    for step in (-1, 1):
        current = day + timedelta(days=step)
        while worked(current):
            length += 1
            current += timedelta(days=step)
    return length
