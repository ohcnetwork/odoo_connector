from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .care_checklist_template import KINDS


class CareChecklist(models.Model):
    _name = "care.checklist"
    _description = "Staff Process"
    _inherit = ["mail.thread"]
    _order = "id desc"

    name = fields.Char(compute="_compute_name", store=True)
    kind = fields.Selection(KINDS, string="Process", required=True, readonly=True)
    template_id = fields.Many2one("care.checklist.template", required=True, readonly=True)
    applicant_id = fields.Many2one("hr.applicant", readonly=True, ondelete="cascade", index=True)
    employee_id = fields.Many2one("hr.employee", readonly=True, ondelete="cascade", index=True)
    department_id = fields.Many2one("hr.department", readonly=True)
    job_id = fields.Many2one("hr.job", string="Job Position", readonly=True)
    company_id = fields.Many2one("res.company", required=True, readonly=True)
    date = fields.Date(string="Start or Last Day", required=True, tracking=True, help="The last working day in an exit.")
    departure_reason_id = fields.Many2one("hr.departure.reason", string="Reason for Leaving", tracking=True)
    interview_on = fields.Datetime(string="Exit Interview")
    note = fields.Html(string="Notes")
    step_ids = fields.One2many("care.checklist.step", "checklist_id", string="Steps")
    progress = fields.Float(compute="_compute_progress", store=True, aggregator="avg")
    is_ready = fields.Boolean(string="Mandatory Steps Done", compute="_compute_progress", store=True)
    state = fields.Selection([("open", "In Progress"), ("done", "Completed"), ("cancelled", "Cancelled")], default="open", required=True, readonly=True, tracking=True)
    closed_on = fields.Date(readonly=True)
    feedback_score = fields.Float(string="Feedback (%)", compute="_compute_feedback", store=True, aggregator="avg")

    @api.depends("kind", "employee_id.name", "applicant_id.partner_name")
    def _compute_name(self):
        labels = dict(self._fields["kind"]._description_selection(self.env))
        for checklist in self:
            person = checklist.employee_id.name or checklist.applicant_id.partner_name or ""
            checklist.name = f"{labels.get(checklist.kind, '')}: {person}"

    @api.depends("step_ids.done", "step_ids.mandatory")
    def _compute_progress(self):
        for checklist in self:
            steps = checklist.step_ids
            checklist.progress = len(steps.filtered("done")) / len(steps) * 100 if steps else 100
            checklist.is_ready = not steps.filtered(lambda step: step.mandatory and not step.done)

    @api.depends("step_ids.answer_id.state", "step_ids.answer_id.user_input_line_ids.value_scale")
    def _compute_feedback(self):
        for checklist in self:
            lines = checklist.sudo().step_ids.answer_id.filtered(lambda answer: answer.state == "done").user_input_line_ids
            scores = [line.value_scale / line.question_id.scale_max * 100 for line in lines if line.answer_type == "scale" and line.question_id.scale_max]
            checklist.feedback_score = sum(scores) / len(scores) if scores else 0

    @api.model
    def _start(self, kind, date, employee=None, applicant=None, **values):
        """Start the process that fits this person. Returns the one already running, or nothing when no rule fits."""
        person = employee or applicant
        running = self.sudo().search(
            [("kind", "=", kind), ("state", "=", "open"), ("employee_id" if employee else "applicant_id", "=", person.id)], limit=1
        )
        company = person.company_id or self.env.company
        template = self.env["care.checklist.template"]._for(kind, person.job_id, person.department_id, company)
        if running or not template:
            return running
        checklist = self.sudo().create(
            {
                "kind": kind, "template_id": template.id, "date": date, "company_id": company.id, "job_id": person.job_id.id,
                "department_id": person.department_id.id, "employee_id": employee.id if employee else False,
                "applicant_id": applicant.id if applicant else False, **values,
            }
        )
        for step in template.step_ids:
            checklist.step_ids.create(
                {
                    "checklist_id": checklist.id, "sequence": step.sequence, "name": step.name, "instructions": step.instructions,
                    "mandatory": step.mandatory, "needs_document": step.needs_document, "survey_id": step.survey_id.id,
                    "due_on": date + timedelta(days=step.days), "user_id": checklist._responsible(step).id,
                }
            )
        checklist.step_ids._announce(self.env._("You have new steps to do"))
        return checklist

    def _responsible(self, step):
        user = self.env["res.users"]
        if step.responsible == "manager":
            user = (self.employee_id.parent_id or self.department_id.manager_id).user_id
        elif step.responsible == "employee":
            user = self.employee_id.user_id
        return user or step.user_id or self.applicant_id.user_id or self.env.user

    def write(self, vals):
        """Moving the last working day moves what is still to do with it."""
        before = {checklist: checklist.date for checklist in self} if vals.get("date") else {}
        result = super().write(vals)
        for checklist, date in before.items():
            for step in checklist.step_ids.filtered(lambda step: not step.done and step.due_on):
                step.due_on += checklist.date - date
        return result

    def action_complete(self):
        for checklist in self:
            if not self.env.user.has_group("hr.group_hr_user"):
                raise AccessError(self.env._("Only HR can complete this."))
            if checklist.state != "open":
                continue
            checklist._check_ready()
            if checklist.kind == "exit":
                checklist._release()
            checklist.write({"state": "done", "closed_on": fields.Date.context_today(checklist)})

    def _check_ready(self):
        missing = self.step_ids.filtered(lambda step: step.mandatory and not step.done)
        if missing:
            raise UserError(self.env._("These mandatory steps aren't done yet:\n%s", "\n".join(missing.mapped("name"))))

    def _release(self):
        """Close the person's record and their Odoo sign-in. Care's own account is closed in Care."""
        if not self.departure_reason_id:
            raise UserError(self.env._("Add the reason for leaving."))
        if self.date > fields.Date.context_today(self):
            raise UserError(self.env._("The last working day is still to come."))
        employee, user = self.employee_id, self.employee_id.user_id
        vals = {"departure_reason_id": self.departure_reason_id.id, "departure_date": self.date}
        if employee.version_id.sudo().contract_date_start and not employee.version_id.sudo().contract_date_end:
            employee.version_id.sudo().contract_date_end = self.date
        employee.write(vals)
        employee.action_archive()
        # An administrator's own account isn't closed by an HR form
        if user and user != self.env.user and not user.has_group("base.group_system"):
            user.sudo().active = False

    def action_cancel(self):
        self.filtered(lambda checklist: checklist.state == "open").state = "cancelled"


class CareChecklistStep(models.Model):
    _name = "care.checklist.step"
    _description = "Staff Process Step"
    _order = "due_on, sequence, id"

    checklist_id = fields.Many2one("care.checklist", required=True, ondelete="cascade", index=True)
    kind = fields.Selection(related="checklist_id.kind", store=True)
    state = fields.Selection(related="checklist_id.state", string="Process Status", store=True)
    person = fields.Char(related="checklist_id.name", string="For")
    sequence = fields.Integer()
    name = fields.Char(string="Step", required=True)
    instructions = fields.Text()
    user_id = fields.Many2one("res.users", string="Responsible", index=True)
    due_on = fields.Date(index=True)
    mandatory = fields.Boolean(default=True)
    needs_document = fields.Boolean(string="Document Needed")
    document = fields.Binary(attachment=True)
    document_name = fields.Char()
    survey_id = fields.Many2one("survey.survey", string="Form")
    answer_id = fields.Many2one("survey.user_input", string="Answers", readonly=True, groups="hr.group_hr_user")
    note = fields.Char()
    done = fields.Boolean(readonly=True)
    done_by_id = fields.Many2one("res.users", readonly=True)
    done_on = fields.Datetime(readonly=True)

    def write(self, vals):
        """People working through their steps may only attach the document and add a note."""
        if not self.env.su and not self.env.user.has_group("hr.group_hr_user") and set(vals) - {"document", "document_name", "note"}:
            raise AccessError(self.env._("Only HR can change the steps."))
        if not self.env.su and {"done", "done_by_id", "done_on"} & set(vals):
            raise AccessError(self.env._("Use the button to finish a step."))
        return super().write(vals)

    def action_done(self):
        for step in self.filtered(lambda step: not step.done):
            if step.user_id != self.env.user and not self.env.user.has_group("hr.group_hr_user"):
                raise AccessError(self.env._("This step belongs to someone else."))
            if step.state != "open":
                raise UserError(self.env._("This process is already closed."))
            if step.needs_document and not step.document:
                raise UserError(self.env._("Attach the document first: %s", step.name))
            if step.survey_id and step.sudo().answer_id.state != "done":
                raise UserError(self.env._("The form has to be filled in first: %s", step.name))
            step._finish()

    def _finish(self):
        self.sudo().write({"done": True, "done_by_id": self.env.uid, "done_on": fields.Datetime.now()})

    def action_reopen(self):
        if not self.env.user.has_group("hr.group_hr_user"):
            raise AccessError(self.env._("Only HR can change the steps."))
        self.filtered(lambda step: step.state == "open").sudo().write({"done": False, "done_by_id": False, "done_on": False})

    def action_open_form(self):
        self.ensure_one()
        step = self.sudo()
        if not step.answer_id:
            step.answer_id = step.survey_id._create_answer(user=self.user_id, check_attempts=False)
        return {"type": "ir.actions.act_url", "url": step.answer_id.get_start_url(), "target": "new"}

    def _announce(self, subject):
        for user, steps in self.filtered(lambda step: step.user_id and not step.done).grouped("user_id").items():
            employee = user.sudo().employee_ids[:1]
            if employee:
                employee._care_notify(subject, [f"{step.checklist_id.name}: {step.name}, {step.due_on:%d %b %Y}" for step in steps])

    @api.model
    def _remind_overdue(self):
        today = fields.Date.context_today(self)
        self.search([("done", "=", False), ("state", "=", "open"), ("due_on", "<=", today)])._announce(self.env._("These steps are due"))
