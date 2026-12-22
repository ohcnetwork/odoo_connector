from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

RATINGS = [("0", "Not rated"), ("1", "Poor"), ("2", "Needs work"), ("3", "Meets expectations"), ("4", "Good"), ("5", "Excellent")]


class CareAppraisalTemplate(models.Model):
    _name = "care.appraisal.template"
    _description = "Appraisal Form"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    job_ids = fields.Many2many("hr.job", string="Job Positions", help="Empty means every position.")
    criterion_ids = fields.One2many("care.appraisal.criterion", "template_id", string="Criteria", copy=True)

    def _for(self, employee):
        templates = self.sudo().search([])
        return templates.filtered(lambda template: employee.job_id and employee.job_id in template.job_ids)[:1] or templates.filtered(
            lambda template: not template.job_ids
        )[:1]


class CareAppraisalCriterion(models.Model):
    _name = "care.appraisal.criterion"
    _description = "Appraisal Criterion"
    _order = "sequence, id"

    template_id = fields.Many2one("care.appraisal.template", required=True, ondelete="cascade")
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True)
    description = fields.Char(string="What to Look At")
    weight = fields.Float(default=1, required=True)

    _weight_positive = models.Constraint("CHECK(weight > 0)", "The weight must be above zero.")


class CareAppraisal(models.Model):
    _name = "care.appraisal"
    _description = "Appraisal"
    _inherit = ["mail.thread"]
    _order = "date_to desc, employee_id"

    employee_id = fields.Many2one("hr.employee", required=True, ondelete="cascade", index=True)
    department_id = fields.Many2one("hr.department", compute="_compute_from_employee", store=True, readonly=False, precompute=True)
    job_id = fields.Many2one("hr.job", string="Job Position", compute="_compute_from_employee", store=True, readonly=False, precompute=True)
    manager_id = fields.Many2one("hr.employee", compute="_compute_from_employee", store=True, readonly=False, precompute=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    template_id = fields.Many2one("care.appraisal.template", string="Form", required=True)
    date_from = fields.Date(string="Period From", required=True)
    date_to = fields.Date(string="Period To", required=True)
    due_on = fields.Date()
    line_ids = fields.One2many("care.appraisal.line", "appraisal_id", string="Ratings")
    employee_comment = fields.Text(string="Employee's Comments")
    # What the manager writes stays out of the person's reach until it's shared, also through the API
    manager_comment_private = fields.Text(groups="base.group_system")
    goals_private = fields.Text(groups="base.group_system")
    manager_comment = fields.Text(string="Manager's Comments", compute="_compute_shared", inverse="_inverse_shared")
    goals = fields.Text(string="Goals for the Next Period", compute="_compute_shared", inverse="_inverse_shared")
    training_ids = fields.Many2many("care.training.course", string="Training Needed")
    score = fields.Float(string="Rating (out of 5)", compute="_compute_score", store=True, aggregator="avg", digits=(3, 2))
    self_score = fields.Float(string="Own Rating (out of 5)", compute="_compute_score", store=True, aggregator="avg", digits=(3, 2))
    state = fields.Selection(
        [("self", "Self Assessment"), ("manager", "Manager's Review"), ("done", "Shared"), ("acknowledged", "Acknowledged")],
        default="self", required=True, readonly=True, copy=False, tracking=True,
    )
    is_mine = fields.Boolean(compute="_compute_role")
    is_manager = fields.Boolean(compute="_compute_role")

    _period = models.Constraint("CHECK(date_from <= date_to)", "The period must end after it starts.")
    _once = models.Constraint("UNIQUE(employee_id, date_from, date_to)", "This person already has an appraisal for the period.")

    @api.depends("employee_id")
    def _compute_from_employee(self):
        for appraisal in self:
            employee = appraisal.employee_id
            appraisal.department_id, appraisal.job_id = employee.department_id, employee.job_id
            appraisal.manager_id = employee.parent_id or employee.department_id.manager_id

    @api.depends("employee_id", "date_to")
    def _compute_display_name(self):
        for appraisal in self:
            appraisal.display_name = f"{appraisal.employee_id.name or ''}, {appraisal.date_to or ''}"

    def _may_see_review(self):
        return self.state in ("done", "acknowledged") or self.is_manager or self.env.su

    @api.depends_context("uid", "su")
    @api.depends("manager_comment_private", "goals_private", "state")
    def _compute_shared(self):
        for appraisal in self:
            visible = appraisal._may_see_review()
            appraisal.manager_comment = visible and appraisal.sudo().manager_comment_private
            appraisal.goals = visible and appraisal.sudo().goals_private

    def _inverse_shared(self):
        for appraisal in self:
            appraisal.sudo().write({"manager_comment_private": appraisal.manager_comment, "goals_private": appraisal.goals})

    @api.depends("line_ids.manager_rating_private", "line_ids.self_rating", "line_ids.weight", "state")
    def _compute_score(self):
        """The manager's rating counts once it's shared."""
        for appraisal in self.sudo():
            for field, score in (("manager_rating_private", "score"), ("self_rating", "self_score")):
                if score == "score" and appraisal.state not in ("done", "acknowledged"):
                    appraisal.score = 0
                    continue
                rated = appraisal.line_ids.filtered(lambda line, field=field: int(line[field] or 0))
                weight = sum(rated.mapped("weight"))
                appraisal[score] = sum(int(line[field]) * line.weight for line in rated) / weight if weight else 0

    @api.depends_context("uid")
    @api.depends("employee_id", "manager_id")
    def _compute_role(self):
        hr = self.env.user.has_group("hr.group_hr_user")
        for appraisal in self:
            appraisal.is_mine = appraisal.sudo().employee_id.user_id == self.env.user
            appraisal.is_manager = (hr and not appraisal.is_mine) or appraisal.sudo().manager_id.user_id == self.env.user

    @api.model_create_multi
    def create(self, vals_list):
        appraisals = super().create(vals_list)
        for appraisal in appraisals.filtered(lambda appraisal: not appraisal.line_ids):
            appraisal.line_ids = [
                (0, 0, {"sequence": criterion.sequence, "name": criterion.name, "description": criterion.description, "weight": criterion.weight})
                for criterion in appraisal.template_id.sudo().criterion_ids
            ]
        return appraisals

    # What each side may write, and when
    SELF_FIELDS = {"employee_comment", "line_ids"}
    MANAGER_FIELDS = {"manager_comment", "goals", "training_ids", "line_ids"}

    def write(self, vals):
        if not self.env.su:
            if "state" in vals:
                raise AccessError(self.env._("Use the buttons to move an appraisal on."))
            hr = self.env.user.has_group("hr.group_hr_user")
            for appraisal in self:
                allowed = set()
                if appraisal.state == "self" and appraisal.is_mine:
                    allowed |= self.SELF_FIELDS
                if appraisal.state in ("self", "manager") and appraisal.is_manager:
                    allowed |= self.MANAGER_FIELDS
                if hr and not appraisal.is_mine and appraisal.state in ("self", "manager"):
                    allowed |= {"due_on", "date_from", "date_to", "manager_id", "department_id", "job_id"}
                if {name for name in vals if not name.startswith(("message_", "activity_"))} - allowed:
                    raise AccessError(self.env._("You can't change this part of the appraisal now."))
        return super().write(vals)

    def _move(self, state, allowed, expected):
        self.ensure_one()
        if not allowed:
            raise AccessError(self.env._("This step belongs to someone else."))
        if self.state != expected:
            raise UserError(self.env._("This appraisal has already moved on."))
        self.sudo().state = state

    def action_self_done(self):
        for appraisal in self:
            if appraisal.is_mine and appraisal.line_ids.filtered(lambda line: not int(line.self_rating or 0)):
                raise UserError(self.env._("Rate yourself on every criterion first."))
            appraisal._move("manager", appraisal.is_mine or appraisal.is_manager, "self")
            appraisal.sudo().manager_id._care_notify(self.env._("An appraisal is ready for your review"), [appraisal.sudo().display_name])

    def action_manager_done(self):
        for appraisal in self:
            if appraisal.is_manager and appraisal.line_ids.filtered(lambda line: not int(line.manager_rating or 0)):
                raise UserError(self.env._("Rate every criterion first."))
            appraisal._move("done", appraisal.is_manager, "manager")
            appraisal.sudo().employee_id._care_notify(self.env._("Your appraisal is ready"), [appraisal.sudo().display_name])

    def action_acknowledge(self):
        for appraisal in self:
            appraisal._move("acknowledged", appraisal.is_mine, "done")


class CareAppraisalLine(models.Model):
    _name = "care.appraisal.line"
    _description = "Appraisal Rating"
    _order = "sequence, id"

    appraisal_id = fields.Many2one("care.appraisal", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer()
    name = fields.Char(string="Criterion", required=True, readonly=True)
    description = fields.Char(readonly=True)
    weight = fields.Float(default=1, readonly=True, aggregator=None)
    self_rating = fields.Selection(RATINGS, string="Own Rating", default="0")
    manager_rating_private = fields.Selection(RATINGS, default="0", groups="base.group_system")
    comment_private = fields.Char(groups="base.group_system")
    manager_rating = fields.Selection(RATINGS, string="Manager's Rating", compute="_compute_shared", inverse="_inverse_shared")
    comment = fields.Char(string="Manager's Remark", compute="_compute_shared", inverse="_inverse_shared")

    @api.depends_context("uid", "su")
    @api.depends("manager_rating_private", "comment_private", "appraisal_id.state")
    def _compute_shared(self):
        for line in self:
            visible = line.appraisal_id._may_see_review()
            line.manager_rating = visible and line.sudo().manager_rating_private
            line.comment = visible and line.sudo().comment_private

    def _inverse_shared(self):
        for line in self:
            line.sudo().write({"manager_rating_private": line.manager_rating, "comment_private": line.comment})

    def write(self, vals):
        if not self.env.su:
            for line in self:
                appraisal, allowed = line.appraisal_id, set()
                if appraisal.state == "self" and appraisal.is_mine:
                    allowed.add("self_rating")
                if appraisal.state in ("self", "manager") and appraisal.is_manager:
                    allowed |= {"manager_rating", "comment"}
                if set(vals) - allowed:
                    raise AccessError(self.env._("You can't change this rating now."))
        return super().write(vals)


class CareAppraisalLaunch(models.TransientModel):
    _name = "care.appraisal.launch"
    _description = "Start Appraisals"

    date_from = fields.Date(string="Period From", required=True)
    date_to = fields.Date(string="Period To", required=True)
    due_on = fields.Date(required=True)
    department_ids = fields.Many2many("hr.department", string="Departments", help="With their sub-departments. Empty means all staff.")

    def action_start(self):
        """One appraisal per person, for everyone who doesn't have one for the period yet."""
        domain = [("company_id", "=", self.env.company.id)]
        if self.department_ids:
            domain.append(("department_id", "child_of", self.department_ids.ids))
        Appraisal, Template = self.env["care.appraisal"], self.env["care.appraisal.template"]
        employees = self.env["hr.employee"].search(domain)
        employees -= Appraisal.search([("date_from", "=", self.date_from), ("date_to", "=", self.date_to)]).employee_id
        vals_list = []
        for employee in employees:
            template = Template._for(employee)
            if not template:
                raise UserError(self.env._("Add an appraisal form for %s first.", employee.job_id.name or self.env._("all positions")))
            vals_list.append(
                {"employee_id": employee.id, "template_id": template.id, "date_from": self.date_from, "date_to": self.date_to, "due_on": self.due_on}
            )
        appraisals = Appraisal.create(vals_list)
        for appraisal in appraisals:
            appraisal.employee_id._care_notify(self.env._("Please complete your self assessment"), [self.env._("Due on %s", appraisal.due_on)])
        action = self.env["ir.actions.act_window"]._for_xml_id("care_hr_development.care_appraisal_action")
        return {**action, "domain": [("id", "in", appraisals.ids)]}
