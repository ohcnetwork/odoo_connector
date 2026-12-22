from odoo import models


class SurveyUserInput(models.Model):
    _inherit = "survey.user_input"

    def _mark_done(self):
        result = super()._mark_done()
        steps = self.env["care.checklist.step"].sudo().search([("answer_id", "in", self.ids), ("done", "=", False), ("state", "=", "open")])
        for step in steps:
            step._finish()
        return result
