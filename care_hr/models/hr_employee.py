from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    x_care_id = fields.Char(string="Care ID", index=True, copy=False, groups="hr.group_hr_user")
    staff_number = fields.Char(string="Staff ID", index=True, copy=False, readonly=True)
    care_roles = fields.Char(string="Roles in Care", readonly=True, copy=False, groups="hr.group_hr_user")

    _staff_number_unique = models.Constraint("UNIQUE(staff_number)", "Another employee already has this staff ID.")
    _x_care_id_unique = models.Constraint("UNIQUE(x_care_id)", "Another employee is already linked to this Care user.")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            # Always from the sequence, so nobody can pick or repeat a number
            vals.pop("staff_number", None)
        employees = super().create(vals_list)
        employees._assign_staff_number()
        return employees

    def write(self, vals):
        if "staff_number" in vals and not self.env.context.get("care_assign_staff_number"):
            raise UserError(_("Staff IDs are given out by the system and can't be changed."))
        return super().write(vals)

    def _assign_staff_number(self):
        for employee in self:
            number = self.env["ir.sequence"].sudo().next_by_code("care.staff.number")
            employee.with_context(care_assign_staff_number=True).staff_number = number

    @api.depends("staff_number")
    @api.depends_context("care_show_staff_number")
    def _compute_display_name(self):
        super()._compute_display_name()
        if self.env.context.get("care_show_staff_number"):
            for employee in self.filtered("staff_number"):
                employee.display_name = f"{employee.display_name} ({employee.staff_number})"

    @api.model
    def _search_display_name(self, operator, value):
        domain = super()._search_display_name(operator, value)
        if operator in ("ilike", "=") and value:
            return ["|", ("staff_number", operator, value), *domain]
        return domain

    care_document_ids = fields.One2many("care.staff.document", "employee_id", string="Staff File", groups="hr.group_hr_user")
    care_family_ids = fields.One2many("care.staff.family", "employee_id", string="Family", groups="hr.group_hr_user")

    # === CARE ===
    @api.model
    def _care_upsert(self, data):
        """Create or update the employee of a Care user."""
        user = self.env["res.users"].with_context(active_test=False).search([("x_care_id", "=", data.x_care_id)], limit=1)
        employee = self.with_context(active_test=False).search([("x_care_id", "=", data.x_care_id)], limit=1)
        if not employee and user:
            # HR may have added this person in Odoo already
            employee = self.with_context(active_test=False).search([("user_id", "=", user.id), ("x_care_id", "=", False), ("company_id", "=", self.env.company.id)], limit=1)
        if not employee and (data.retired or not data.departments):
            return employee
        departments = [self._care_department(department) for department in data.departments]
        vals = {
            "name": data.name,
            "active": not data.retired,
            "work_email": data.email or False,
            "work_phone": data.phone or False,
            "care_roles": ", ".join(data.roles) or False,
        }
        # HR may fill these in Odoo, so Care's blanks don't clear them
        if data.birthday:
            vals["birthday"] = data.birthday
        if data.gender:
            vals["sex"] = data.gender if data.gender in ("male", "female") else "other"
        # Care allows several departments and Odoo one: keep HR's choice while Care still has it
        if departments and employee.department_id.id not in departments:
            vals["department_id"] = departments[0]
        elif not departments and employee.department_id.x_care_id:
            vals["department_id"] = False
        if data.job_title and not employee.job_title:
            vals["job_title"] = data.job_title
        if employee:
            employee.write({**vals, "x_care_id": data.x_care_id})
        else:
            employee = self.with_context(care_existing_staff=data.existing).create({**vals, "x_care_id": data.x_care_id, "user_id": user.id})
        if user and not employee.user_id:
            employee.user_id = user
        return employee

    @api.model
    def _care_department(self, data):
        """ID of the Odoo department for a Care department, after its parent."""
        Department = self.env["hr.department"]
        department = Department.search([("x_care_id", "=", data.x_care_id)], limit=1)
        vals = {"name": data.name, "parent_id": self._care_department(data.parent) if data.parent else False}
        if not department:
            department = Department.create({**vals, "x_care_id": data.x_care_id})
        elif department.name != vals["name"] or department.parent_id.id != vals["parent_id"]:
            department.write(vals)
        return department.id

    def _care_notify(self, subject, body):
        """Tell staff something, by Odoo inbox or email as each has chosen, and by email when they have no user."""
        if isinstance(body, list):
            body = Markup("<ul>%s</ul>") % Markup("").join(Markup("<li>%s</li>") % line for line in body)
        for employee in self.sudo():
            partner = employee.user_id.partner_id or employee.work_contact_id
            if partner:
                partner.message_notify(subject=subject, body=body, partner_ids=partner.ids, email_layout_xmlid="mail.mail_notification_light")

    def _care_self_service(self):
        """What Care shows staff about themselves. Other Care HR add-ons add their part."""
        self.ensure_one()
        return {
            "staff_number": self.staff_number,
            "name": self.name,
            "department": self.department_id.name or None,
            "job_title": self.job_title or None,
            "manager": self.parent_id.name or None,
        }

    def action_care_give_access(self):
        """Community has no per-user fee, so staff can sign in to Odoo for their roster, leave and payslips."""
        for employee in self:
            user = employee.user_id.sudo()
            if not user:
                raise UserError(_("%s isn't linked to a Care user yet.", employee.name))
            if not user.email:
                raise UserError(_("Add an email address for %s first: the invitation goes there.", employee.name))
            if user.share:
                user.group_ids = [(6, 0, self.env.ref("base.group_user").ids)]
            user.action_reset_password()


class HrEmployeePublic(models.Model):
    _inherit = "hr.employee.public"

    staff_number = fields.Char(string="Staff ID", readonly=True)
