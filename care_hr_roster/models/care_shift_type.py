from odoo import api, fields, models
from odoo.exceptions import ValidationError


class CareShiftType(models.Model):
    _name = "care.shift.type"
    _description = "Shift Type"
    _order = "sequence, start_hour"

    name = fields.Char(required=True)
    code = fields.Char(required=True, help="Shown on the printed roster, for example M, E or N.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    start_hour = fields.Float(string="Starts At", required=True)
    end_hour = fields.Float(string="Ends At", required=True, help="Earlier than the start means the next day.")
    break_hours = fields.Float(string="Break (hours)")
    hours = fields.Float(string="Working Hours", compute="_compute_hours", store=True)
    is_night = fields.Boolean(string="Night Duty")
    color = fields.Integer()
    company_id = fields.Many2one("res.company", help="Empty means every company.")

    @api.depends("start_hour", "end_hour", "break_hours")
    def _compute_hours(self):
        for shift_type in self:
            length = shift_type.end_hour - shift_type.start_hour
            shift_type.hours = (length if length > 0 else length + 24) - shift_type.break_hours

    @api.constrains("start_hour", "end_hour", "break_hours")
    def _check_hours(self):
        for shift_type in self:
            if not (0 <= shift_type.start_hour < 24 and 0 <= shift_type.end_hour <= 24):
                raise ValidationError(self.env._("Shift times must be between 00:00 and 24:00."))
            if shift_type.break_hours < 0 or shift_type.hours <= 0:
                raise ValidationError(self.env._("The break can't be longer than the shift."))
