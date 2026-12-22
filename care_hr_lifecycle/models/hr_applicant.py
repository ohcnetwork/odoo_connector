from odoo import api, fields, models


class HrApplicant(models.Model):
    _inherit = "hr.applicant"

    care_checklist_ids = fields.One2many("care.checklist", "applicant_id")
    care_progress = fields.Float(string="Checklist", compute="_compute_care_progress")

    @api.depends("care_checklist_ids.progress")
    def _compute_care_progress(self):
        for applicant in self:
            applicant.care_progress = applicant.care_checklist_ids[:1].progress

    @api.model_create_multi
    def create(self, vals_list):
        applicants = super().create(vals_list)
        for applicant in applicants.filtered("job_id"):
            self.env["care.checklist"]._start("recruitment", fields.Date.context_today(self), applicant=applicant)
        return applicants

    def write(self, vals):
        if vals.get("stage_id") and self.env["hr.recruitment.stage"].browse(vals["stage_id"]).hired_stage:
            self._care_check_hiring()
        return super().write(vals)

    def _care_check_hiring(self):
        """Nobody is hired while a mandatory step is open, for example a missing background check."""
        for checklist in self.sudo().care_checklist_ids.filtered(lambda checklist: checklist.state == "open"):
            checklist._check_ready()

    def create_employee_from_applicant(self):
        self._care_check_hiring()
        action = super().create_employee_from_applicant()
        self.sudo().care_checklist_ids.filtered(lambda checklist: checklist.state == "open").write(
            {"state": "done", "closed_on": fields.Date.context_today(self)}
        )
        return action

    def action_care_checklist(self):
        self.ensure_one()
        checklist = self.care_checklist_ids[:1] or self.env["care.checklist"]._start("recruitment", fields.Date.context_today(self), applicant=self)
        return self.env["hr.employee"]._care_open_checklist(checklist)
