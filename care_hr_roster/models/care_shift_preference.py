from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .care_staffing_need import WEEKDAYS


class CareShiftPreference(models.Model):
    _name = "care.shift.preference"
    _description = "Shift Preference"
    _order = "employee_id, date_from"

    employee_id = fields.Many2one("hr.employee", required=True, ondelete="cascade", index=True, default=lambda self: self.env.user.employee_id)
    kind = fields.Selection([("off", "Can't work"), ("prefer", "Prefers"), ("avoid", "Would rather not")], required=True, default="off")
    shift_type_id = fields.Many2one("care.shift.type", string="Shift", help="Empty means the whole day.")
    weekday = fields.Selection(WEEKDAYS, help="Empty means every day in the period.")
    date_from = fields.Date(string="From")
    date_to = fields.Date(string="To")
    note = fields.Char(string="Reason")

    @api.constrains("date_from", "date_to", "weekday", "shift_type_id")
    def _check_scope(self):
        for preference in self:
            if preference.date_from and preference.date_to and preference.date_from > preference.date_to:
                raise ValidationError(self.env._("The last day can't be before the first."))
            if not (preference.weekday or preference.date_from or preference.shift_type_id):
                raise ValidationError(self.env._("Choose a weekday, a period or a shift."))

    def _matches(self, day, shift_type):
        return (
            (not self.shift_type_id or self.shift_type_id == shift_type)
            and (not self.weekday or int(self.weekday) == day.weekday())
            and (not self.date_from or self.date_from <= day)
            and (not self.date_to or self.date_to >= day)
        )
