from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class CareShiftSwap(models.Model):
    _name = "care.shift.swap"
    _description = "Shift Change Request"
    _inherit = ["mail.thread"]
    _order = "id desc"

    kind = fields.Selection(
        [("swap", "Swap with a colleague"), ("give", "Give to a colleague"), ("change", "Change to another shift"), ("drop", "Can't work it")],
        string="Request", required=True, default="swap",
    )
    shift_id = fields.Many2one("care.shift", string="My Shift", required=True, ondelete="cascade")
    # Who had the shift when it was chosen. It doesn't follow the shift to its next owner
    employee_id = fields.Many2one("hr.employee", string="Requested By", compute="_compute_employee_id", store=True)
    department_id = fields.Many2one(related="shift_id.department_id", store=True)
    colleague_id = fields.Many2one("hr.employee", domain="[('department_id', '=', department_id)]")
    colleague_shift_id = fields.Many2one("care.shift", string="Their Shift", ondelete="cascade")
    new_shift_type_id = fields.Many2one("care.shift.type", string="New Shift")
    reason = fields.Text(required=True)
    state = fields.Selection(
        [
            ("draft", "New"), ("colleague", "Waiting for Colleague"), ("manager", "Waiting for Approval"),
            ("approved", "Approved"), ("refused", "Refused"), ("cancelled", "Cancelled"),
        ],
        default="draft", required=True, readonly=True, copy=False, tracking=True,
    )
    decided_by_id = fields.Many2one("res.users", string="Decided By", readonly=True, copy=False)
    is_mine = fields.Boolean(compute="_compute_role")
    is_colleague = fields.Boolean(compute="_compute_role")
    is_manager = fields.Boolean(compute="_compute_role")

    @api.depends("shift_id")
    def _compute_employee_id(self):
        for request in self:
            request.employee_id = request.shift_id.employee_id

    @api.depends_context("uid")
    @api.depends("shift_id", "colleague_id")
    def _compute_role(self):
        for request in self:
            sudo = request.sudo()
            request.is_mine = sudo.employee_id.user_id == self.env.user
            request.is_colleague = sudo.colleague_id.user_id == self.env.user
            request.is_manager = sudo.department_id._care_can_roster(self.env.user)

    @api.constrains("kind", "shift_id", "colleague_id", "colleague_shift_id", "new_shift_type_id")
    def _check_request(self):
        for request in self.sudo():
            if request.kind == "swap" and (not request.colleague_shift_id or request.colleague_shift_id.employee_id != request.colleague_id):
                raise ValidationError(self.env._("Choose the colleague's shift that you want."))
            if request.kind in ("swap", "give") and (not request.colleague_id or request.colleague_id == request.employee_id):
                raise ValidationError(self.env._("Choose a colleague."))
            if request.kind == "change" and not request.new_shift_type_id:
                raise ValidationError(self.env._("Choose the shift you would like instead."))

    @api.model_create_multi
    def create(self, vals_list):
        requests = super().create([{key: value for key, value in vals.items() if key not in ("state", "decided_by_id", "employee_id")} for vals in vals_list])
        for request in requests:
            if not request.is_mine and not request.is_manager:
                raise AccessError(self.env._("You can only ask to change your own shifts."))
        return requests

    def write(self, vals):
        if not self.env.su and {"state", "decided_by_id", "employee_id"} & set(vals):
            raise AccessError(self.env._("Use the buttons to answer a request."))
        if not self.env.su and any(request.state != "draft" for request in self):
            raise UserError(self.env._("This request was already sent. Cancel it and make a new one."))
        return super().write(vals)

    def _expect(self, state, allowed):
        self.ensure_one()
        if not allowed:
            raise AccessError(self.env._("You can't do this for this request."))
        if self.state != state:
            raise UserError(self.env._("Someone has already answered this request."))

    def action_submit(self):
        self._expect("draft", self.is_mine or self.is_manager)
        if self.sudo().shift_id.end < fields.Datetime.now():
            raise UserError(self.env._("This shift is already over."))
        if self.kind in ("swap", "give"):
            self.sudo().state = "colleague"
            self.sudo().colleague_id._care_notify(self.env._("%s asks to change shifts with you", self.sudo().employee_id.name), self._summary())
        else:
            self._to_manager()

    def action_accept(self):
        self._expect("colleague", self.is_colleague)
        self._to_manager()

    def _to_manager(self):
        self.sudo().state = "manager"
        manager = self.sudo().department_id.manager_id
        if manager:
            manager._care_notify(self.env._("A shift change needs your approval"), self._summary())

    def action_approve(self):
        self._expect("manager", self.is_manager)
        request = self.sudo()
        shift, other = request.shift_id, request.colleague_shift_id
        if shift.employee_id != request.employee_id or (request.kind == "swap" and other.employee_id != request.colleague_id):
            raise UserError(self.env._("The roster has changed since this request was made."))
        quiet = {"care_no_shift_notice": True}
        requester, colleague = request.employee_id, request.colleague_id
        if request.kind == "swap":
            # Both are free for a moment, so neither counts as overlapping the other
            (shift + other).with_context(**quiet).employee_id = False
            shift.with_context(**quiet).employee_id = colleague
            other.with_context(**quiet).employee_id = requester
        elif request.kind == "give":
            shift.with_context(**quiet).employee_id = colleague
        elif request.kind == "change":
            shift.with_context(**quiet).shift_type_id = request.new_shift_type_id
        else:
            shift.with_context(**quiet).employee_id = False
        changed = shift + (other if request.kind == "swap" else other.browse())
        self.env.flush_all()
        changed.invalidate_recordset(["problem", "blocked"])
        if blocked := changed.filtered("blocked"):
            raise UserError(self.env._("This would break the duty rules:\n%s", "\n".join(f"{s.employee_id.name}: {s.problem}" for s in blocked)))
        request.write({"state": "approved", "decided_by_id": self.env.uid})
        (requester | colleague)._care_notify(self.env._("The shift change was approved"), request._summary(requester))

    def action_refuse(self):
        self._expect(self.state if self.state in ("colleague", "manager") else "manager", self.is_colleague if self.state == "colleague" else self.is_manager)
        self.sudo().write({"state": "refused", "decided_by_id": self.env.uid})
        self.sudo().employee_id._care_notify(self.env._("Your shift change request was refused"), self._summary())

    def action_cancel(self):
        if self.state not in ("draft", "colleague", "manager"):
            raise UserError(self.env._("Someone has already answered this request."))
        self._expect(self.state, self.is_mine or self.is_manager)
        self.sudo().state = "cancelled"

    def _summary(self, requester=None):
        request = self.sudo()
        lines = [f"{(requester or request.employee_id).name}: {request.shift_id._describe()}"]
        if request.kind == "swap":
            lines.append(f"{request.colleague_id.name}: {request.colleague_shift_id._describe()}")
        elif request.kind == "give":
            lines.append(self.env._("To %s", request.colleague_id.name))
        elif request.kind == "change":
            lines.append(self.env._("To the %s shift", request.new_shift_type_id.name))
        lines.append(self.env._("Reason: %s", request.reason))
        return lines
