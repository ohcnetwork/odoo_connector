from odoo import models


class HrDepartment(models.Model):
    _inherit = "hr.department"

    def _care_can_roster(self, user):
        """Roster managers handle every department, and a department's manager their own."""
        if user.has_group("care_hr_roster.group_roster_manager"):
            return True
        return bool(self) and all(user in department.manager_id.user_id for department in self.sudo())
