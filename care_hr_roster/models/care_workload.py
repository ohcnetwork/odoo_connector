import math
from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models

HISTORY_WEEKS = 8


class CareWorkload(models.Model):
    """Patients under a department on a day. Care sends it, and it can be typed in or imported."""

    _name = "care.workload"
    _description = "Daily Workload"
    _order = "date desc, department_id"

    department_id = fields.Many2one("hr.department", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="department_id.company_id", store=True)
    date = fields.Date(required=True, index=True)
    patients = fields.Integer(required=True)

    _department_date_unique = models.Constraint("UNIQUE(department_id, date)", "This day already has a workload for the department.")

    @api.model
    def _expected(self, department, days):
        """
        Expected patients per day: the average of the same weekday in the last eight weeks, moved by the trend between
        the older and the newer half. None for days without any history.
        """
        today = fields.Date.context_today(self)
        history = self.sudo().search(
            [("department_id", "=", department.id), ("date", ">=", today - timedelta(weeks=HISTORY_WEEKS)), ("date", "<", today)]
        )
        by_weekday = defaultdict(list)
        middle, older, newer = today - timedelta(weeks=HISTORY_WEEKS / 2), [], []
        for record in history:
            by_weekday[record.date.weekday()].append(record.patients)
            (older if record.date < middle else newer).append(record.patients)
        growth = 1.0
        if len(older) >= 7 and len(newer) >= 7 and sum(older):
            # The halves are four weeks apart, and the average sits two weeks behind the newest one
            growth = (sum(newer) / len(newer)) / (sum(older) / len(older))
            growth = min(max(math.sqrt(growth), 0.5), 2)
        overall = [record.patients for record in history]
        expected = {}
        for day in days:
            same_day = by_weekday[day.weekday()] or overall
            expected[day] = sum(same_day) / len(same_day) * growth if same_day else None
        return expected


class CareStaffingForecast(models.Model):
    _name = "care.staffing.forecast"
    _description = "Staffing Forecast"
    _order = "date, department_id, shift_type_id"

    date = fields.Date(required=True, index=True)
    department_id = fields.Many2one("hr.department", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="department_id.company_id", store=True)
    need_id = fields.Many2one("care.staffing.need", required=True, ondelete="cascade")
    shift_type_id = fields.Many2one(related="need_id.shift_type_id", store=True)
    job_id = fields.Many2one(related="need_id.job_id", store=True)
    expected_patients = fields.Float(aggregator="avg")
    staff_needed = fields.Integer()
    staff_planned = fields.Integer()
    shortfall = fields.Integer()

    @api.model
    def _refresh(self, weeks=4):
        """Rebuild the coming weeks. Runs each night, and from the button on the forecast."""
        today = fields.Date.context_today(self)
        days = [today + timedelta(days=offset) for offset in range(weeks * 7)]
        self.sudo().search([]).unlink()
        vals_list = []
        for department, needs in self.env["care.staffing.need"].sudo().search([]).grouped("department_id").items():
            expected = self.env["care.workload"]._expected(department, days)
            for need in needs:
                planned = need._planned(days[0], days[-1])
                for day in filter(need._applies_on, days):
                    needed = need._staff_for(expected[day])
                    vals_list.append(
                        {
                            "date": day, "department_id": department.id, "need_id": need.id, "expected_patients": expected[day] or 0,
                            "staff_needed": needed, "staff_planned": planned[day], "shortfall": max(needed - planned[day], 0),
                        }
                    )
        self.sudo().create(vals_list)

    @api.model
    def action_refresh(self):
        self._refresh()
        return self.env["ir.actions.act_window"]._for_xml_id("care_hr_roster.care_staffing_forecast_action")


class CareStaffingNeed(models.Model):
    _inherit = "care.staffing.need"

    def _planned(self, date_from, date_to):
        """Shifts with someone on them that count towards this need, per day."""
        domain = [
            ("department_id", "=", self.department_id.id), ("shift_type_id", "=", self.shift_type_id.id), ("employee_id", "!=", False),
            ("date", ">=", date_from), ("date", "<=", date_to),
        ]
        count = defaultdict(int)
        for shift in self.env["care.shift"].sudo().search(domain):
            if self._qualifies(shift.employee_id):
                count[shift.date] += 1
        return count

    def _qualifies(self, employee):
        employee = employee.sudo()
        return (not self.job_id or employee.job_id == self.job_id) and (not self.skill_id or self.skill_id in employee.skill_ids)
