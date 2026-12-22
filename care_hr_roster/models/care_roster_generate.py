from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .care_shift import shift_times


class CareRosterGenerate(models.TransientModel):
    _name = "care.roster.generate"
    _description = "Generate Roster"

    department_id = fields.Many2one("hr.department", required=True)
    date_from = fields.Date(string="From", required=True, default=lambda self: self._next_monday())
    date_to = fields.Date(string="To", required=True, default=lambda self: self._next_monday() + timedelta(days=6))
    use_forecast = fields.Boolean(string="Use Expected Patients", default=True, help="Staff to the ratio for the patients expected from past workload.")
    replace_drafts = fields.Boolean(string="Replace Draft Shifts", help="Otherwise only gaps are filled.")

    @api.model
    def _next_monday(self):
        today = fields.Date.context_today(self)
        return today + timedelta(days=7 - today.weekday())

    def action_generate(self):
        self.ensure_one()
        if not self.department_id._care_can_roster(self.env.user):
            raise AccessError(self.env._("You don't manage the roster of this department."))
        if self.date_to < self.date_from or (self.date_to - self.date_from).days > 62:
            raise UserError(self.env._("Choose a period of up to two months."))
        self.sudo()._generate()
        action = self.env["ir.actions.act_window"]._for_xml_id("care_hr_roster.care_shift_action")
        action["domain"] = [("department_id", "=", self.department_id.id), ("date", ">=", self.date_from), ("date", "<=", self.date_to)]
        action["context"] = {"initial_date": str(self.date_from), "default_department_id": self.department_id.id}
        return action

    def _generate(self):
        """
        Fill the hardest shifts first, and give each to the person it suits best: someone who asked for it, then whoever
        has worked the fewest hours and the fewest nights. A shift nobody may take is left open for the manager.
        """
        Shift, department = self.env["care.shift"], self.department_id
        needs = self.env["care.staffing.need"].search([("department_id", "=", department.id)])
        if not needs:
            raise UserError(self.env._("Set how many staff %s needs first, under Configuration.", department.name))
        in_period = [("department_id", "=", department.id), ("date", ">=", self.date_from), ("date", "<=", self.date_to)]
        if self.replace_drafts:
            Shift.search([*in_period, ("state", "=", "draft")]).unlink()
        # Open shifts are made again below, so a second run can fill the ones that got someone in the meantime
        Shift.search([*in_period, ("state", "=", "draft"), ("employee_id", "=", False)]).unlink()

        days = [self.date_from + timedelta(days=offset) for offset in range((self.date_to - self.date_from).days + 1)]
        expected = self.env["care.workload"]._expected(department, days) if self.use_forecast else dict.fromkeys(days)
        employees = self.env["hr.employee"].search([("department_id", "=", department.id)])
        company = department.company_id or self.env.company
        rule = self.env["care.duty.rule"]._for(department, company)
        leaves = Shift._leave_by_employee(employees, self.date_from, self.date_to)
        preferences = self.env["care.shift.preference"].search([("employee_id", "in", employees.ids)]).grouped("employee_id")
        slots = defaultdict(list, {key: [slot for _id, slot in value] for key, value in Shift._slots_by_employee(employees, self.date_from, self.date_to).items()})
        tz = company.resource_calendar_id.tz or "UTC"
        no_preference = self.env["care.shift.preference"]

        gaps = []
        for need in needs:
            planned, qualified = need._planned(self.date_from, self.date_to), employees.filtered(need._qualifies)
            for day in filter(need._applies_on, days):
                gaps += [(day, len(qualified), need, qualified)] * max(need._staff_for(expected[day]) - planned[day], 0)
        gaps.sort(key=lambda gap: (gap[0], gap[1], not gap[2].shift_type_id.is_night, gap[2].id))

        vals_list = []
        for day, _count, need, qualified in gaps:
            shift_type = need.shift_type_id
            start, end = shift_times(shift_type, day, tz)
            slot = (day, start, end, shift_type.hours, shift_type.is_night)
            best, best_score = None, None
            for employee in qualified:
                kinds = {preference.kind for preference in preferences.get(employee, no_preference) if preference._matches(day, shift_type)}
                if "off" in kinds or any(first < end and start < last for first, last in leaves[employee.id]):
                    continue
                if rule._problems(slot, slots[employee.id]):
                    continue
                in_range = [other for other in slots[employee.id] if self.date_from <= other[0] <= self.date_to]
                nights = sum(other[4] for other in in_range) if shift_type.is_night else 0
                wish = -1 if "prefer" in kinds else 1 if "avoid" in kinds else 0
                # A wish is worth about one shift, so it can't leave a colleague with all the work
                score = (sum(other[3] for other in in_range) + (wish + nights) * shift_type.hours, employee.id)
                if best is None or score < best_score:
                    best, best_score = employee, score
            if best:
                slots[best.id].append(slot)
            vals_list.append(
                {
                    "employee_id": best.id if best else False, "department_id": department.id, "company_id": company.id,
                    "shift_type_id": shift_type.id, "date": day, "job_id": need.job_id.id, "skill_id": need.skill_id.id,
                }
            )
        return Shift.create(vals_list)
