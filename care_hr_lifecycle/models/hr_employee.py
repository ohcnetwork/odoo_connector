from odoo import api, fields, models
from odoo.exceptions import UserError


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    care_checklist_ids = fields.One2many("care.checklist", "employee_id", groups="hr.group_hr_user")

    @api.model_create_multi
    def create(self, vals_list):
        employees = super().create(vals_list)
        # Staff who already work here don't go through induction when Care first sends them
        if not self.env.context.get("care_existing_staff"):
            for employee in employees.filtered("active"):
                self.env["care.checklist"]._start("induction", fields.Date.context_today(self), employee=employee)
        return employees

    @api.model
    def _care_open_checklist(self, checklist):
        if not checklist:
            raise UserError(self.env._("No checklist fits this person. Add one under Employees, Configuration, Process Rules."))
        return {"type": "ir.actions.act_window", "res_model": "care.checklist", "res_id": checklist.id, "view_mode": "form"}

    def action_care_exit(self):
        self.ensure_one()
        last_day = self.version_id.contract_date_end or fields.Date.context_today(self)
        return self._care_open_checklist(self.env["care.checklist"]._start("exit", last_day, employee=self))

    def _care_self_service(self):
        steps = self.env["care.checklist.step"].sudo().search(
            [("user_id", "=", self.user_id.id), ("done", "=", False), ("state", "=", "open")]
        ) if self.user_id else []
        return {
            **super()._care_self_service(),
            "steps": [{"id": step.id, "process": step.person, "name": step.name, "due_on": str(step.due_on), "instructions": step.instructions or None} for step in steps],
        }
