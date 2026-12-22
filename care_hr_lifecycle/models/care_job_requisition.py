from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class CareJobRequisition(models.Model):
    _name = "care.job.requisition"
    _description = "Job Requisition"
    _inherit = ["mail.thread"]
    _order = "id desc"

    job_id = fields.Many2one("hr.job", string="Job Position", required=True)
    department_id = fields.Many2one("hr.department", compute="_compute_department_id", store=True, readonly=False)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    count = fields.Integer(string="Staff to Hire", required=True, default=1)
    needed_by = fields.Date()
    reason = fields.Text(required=True)
    requested_by_id = fields.Many2one("res.users", default=lambda self: self.env.user, readonly=True)
    approved_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    state = fields.Selection(
        [("draft", "Draft"), ("submitted", "Waiting for Approval"), ("approved", "Approved"), ("refused", "Refused")],
        default="draft", required=True, readonly=True, copy=False, tracking=True,
    )

    @api.depends("job_id")
    def _compute_department_id(self):
        for requisition in self:
            requisition.department_id = requisition.job_id.department_id or requisition.department_id

    @api.depends("job_id", "count")
    def _compute_display_name(self):
        for requisition in self:
            requisition.display_name = f"{requisition.job_id.name} ({requisition.count})"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not self.env.su:
                vals.update(state="draft", approved_by_id=False, requested_by_id=self.env.uid)
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and {"state", "approved_by_id", "requested_by_id"} & set(vals):
            raise AccessError(self.env._("Use the buttons to answer a requisition."))
        if not self.env.su and any(requisition.state != "draft" for requisition in self):
            raise UserError(self.env._("This requisition was already submitted."))
        return super().write(vals)

    def action_submit(self):
        for requisition in self:
            if requisition.count < 1:
                raise UserError(self.env._("Ask for at least one person."))
            if requisition.state == "draft":
                requisition.sudo().state = "submitted"

    def _decide(self, state):
        if not self.env.user.has_group("hr.group_hr_manager"):
            raise AccessError(self.env._("Only an HR administrator can decide this."))
        submitted = self.filtered(lambda requisition: requisition.state == "submitted")
        submitted.sudo().write({"state": state, "approved_by_id": self.env.uid})
        return submitted

    def action_approve(self):
        for requisition in self._decide("approved"):
            job = requisition.sudo().job_id
            job.no_of_recruitment += requisition.count

    def action_refuse(self):
        self._decide("refused")
