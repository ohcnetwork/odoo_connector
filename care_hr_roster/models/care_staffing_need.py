import math

from odoo import api, fields, models
from odoo.exceptions import ValidationError

WEEKDAYS = [("0", "Monday"), ("1", "Tuesday"), ("2", "Wednesday"), ("3", "Thursday"), ("4", "Friday"), ("5", "Saturday"), ("6", "Sunday")]


class CareStaffingNeed(models.Model):
    """One line of a department's roster template."""

    _name = "care.staffing.need"
    _description = "Staff Needed"
    _order = "department_id, sequence, id"

    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    department_id = fields.Many2one("hr.department", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="department_id.company_id", store=True)
    shift_type_id = fields.Many2one("care.shift.type", required=True)
    weekday = fields.Selection(WEEKDAYS, help="Empty means every day.")
    job_id = fields.Many2one("hr.job", string="Job Position")
    skill_id = fields.Many2one("hr.skill", string="Skill")
    minimum = fields.Integer(string="Minimum Staff", required=True, default=1)
    patients_per_staff = fields.Float(
        help="The staffing ratio you must keep, for example 6 for one nurse to six patients. Empty uses only the minimum.",
    )

    @api.constrains("minimum", "patients_per_staff")
    def _check_numbers(self):
        for need in self:
            if need.minimum < 0 or need.patients_per_staff < 0:
                raise ValidationError(self.env._("Staff numbers can't be negative."))

    def _applies_on(self, day):
        return not self.weekday or int(self.weekday) == day.weekday()

    def _staff_for(self, patients):
        """Staff for this many patients, never under the minimum."""
        self.ensure_one()
        by_ratio = math.ceil(patients / self.patients_per_staff) if self.patients_per_staff and patients else 0
        return max(self.minimum, by_ratio)
