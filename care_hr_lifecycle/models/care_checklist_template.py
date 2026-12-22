from odoo import api, fields, models

KINDS = [("recruitment", "Recruitment"), ("induction", "Induction"), ("exit", "Exit")]


class CareChecklistTemplate(models.Model):
    _name = "care.checklist.template"
    _description = "Staff Process Rule"
    _order = "kind, sequence, id"

    name = fields.Char(required=True)
    kind = fields.Selection(KINDS, string="Process", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", help="Empty means every company.")
    job_ids = fields.Many2many("hr.job", string="Job Positions", help="Empty means every position.")
    department_ids = fields.Many2many("hr.department", string="Departments", help="With their sub-departments. Empty means every department.")
    step_ids = fields.One2many("care.checklist.template.step", "template_id", copy=True)

    @api.model
    def _for(self, kind, job, department, company):
        """The first template that fits. Put the specific ones above the general one."""
        for template in self.sudo().search([("kind", "=", kind), ("company_id", "in", [False, company.id])]):
            fits_job = not template.job_ids or job in template.job_ids
            fits_department = not template.department_ids or (
                department and department in self.env["hr.department"].sudo().search([("id", "child_of", template.department_ids.ids)])
            )
            if fits_job and fits_department:
                return template
        return self


class CareChecklistTemplateStep(models.Model):
    _name = "care.checklist.template.step"
    _description = "Staff Process Step"
    _order = "sequence, id"

    template_id = fields.Many2one("care.checklist.template", required=True, ondelete="cascade")
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Step", required=True)
    instructions = fields.Text()
    responsible = fields.Selection(
        [("hr", "HR"), ("manager", "Their manager"), ("employee", "The person"), ("user", "Someone else")], required=True, default="hr"
    )
    user_id = fields.Many2one("res.users", domain=[("share", "=", False)], help="Used for Someone else, and for HR when set.")
    days = fields.Integer(string="Due After (days)", help="From the start. In an exit, from the last working day, so -3 is three days before it.")
    mandatory = fields.Boolean(default=True)
    needs_document = fields.Boolean(string="Document Needed")
    survey_id = fields.Many2one("survey.survey", string="Form", help="Done once the person has filled this in.")
