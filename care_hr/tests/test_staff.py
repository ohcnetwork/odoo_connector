import base64
import json
from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestStaff(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = cls.env.ref("hr.group_hr_manager") + cls.env.ref("base.group_user")
        cls.api_user = cls._user("care-api", "care-api-secret", groups)
        cls._user("no-hr", "no-hr-secret-1", cls.env.ref("base.group_user"))

    @classmethod
    def _user(cls, login, password, groups):
        return cls.env["res.users"].create(
            {"name": login, "login": login, "password": password, "group_ids": [Command.set(groups.ids)]}
        )

    def call(self, path, data=None, login="care-api", password="care-api-secret"):
        headers = {"Authorization": "Basic " + base64.b64encode(f"{login}:{password}".encode()).decode()}
        response = self.url_open(path, data=json.dumps(data) if data else None, headers=headers)
        return response.status_code, response.json()

    def sync(self, **changes):
        ward = {"x_care_id": "ward", "name": "Ward 1", "parent": {"x_care_id": "root", "name": "Hospital"}}
        data = {"x_care_id": "nurse", "name": "Anu", "email": "anu@example.com", "birthday": "1990-05-04"}
        return self.call("/api/care/hr/employee", {**data, "gender": "female", "departments": [ward], "roles": ["Nurse"], **changes})

    def employee(self):
        return self.env["hr.employee"].with_context(active_test=False).search([("x_care_id", "=", "nurse")])

    def test_care_user_becomes_one_employee(self):
        status, body = self.sync()
        self.assertEqual(status, 200, body)
        self.sync(name="Anu Thomas")
        employee = self.employee()
        self.assertEqual(len(employee), 1)
        self.assertEqual(employee.name, "Anu Thomas")
        self.assertEqual(employee.staff_number, body["employee"]["staff_number"])
        self.assertEqual(employee.department_id.name, "Ward 1")
        self.assertEqual(employee.department_id.parent_id.name, "Hospital")
        self.assertEqual((employee.sex, str(employee.birthday), employee.care_roles), ("female", "1990-05-04", "Nurse"))

    def test_what_hr_entered_survives_a_sync(self):
        self.sync()
        self.employee().write({"job_title": "Head Nurse"})
        self.sync(birthday=None, job_title="Nurse")
        self.assertEqual(self.employee().job_title, "Head Nurse")
        self.assertEqual(str(self.employee().birthday), "1990-05-04")

    def test_an_employee_hr_added_is_taken_over(self):
        user = self.env["res.users"].create({"name": "Anu", "login": "anu", "x_care_id": "nurse"})
        employee = self.env["hr.employee"].create({"name": "Anu", "user_id": user.id})
        status, body = self.sync()
        self.assertEqual((status, body["employee"]["id"]), (200, employee.id), body)
        self.assertEqual(self.employee(), employee)

    def test_leaving_the_last_department(self):
        self.assertIsNone(self.sync(departments=[])[1]["employee"])  # never was staff
        self.sync()
        self.sync(departments=[], roles=[])
        employee = self.employee()
        self.assertEqual((employee.active, employee.department_id.id, employee.care_roles), (True, False, False))

    def test_a_retired_care_user_is_archived_and_can_return(self):
        self.sync()
        self.sync(retired=True)
        self.assertFalse(self.employee().active)
        self.sync()
        self.assertTrue(self.employee().active)

    def test_staff_numbers_are_unique_and_fixed(self):
        first, second = self.env["hr.employee"].create([{"name": "A", "staff_number": "MINE"}, {"name": "B"}])
        self.assertTrue(first.staff_number.startswith("EMP"))
        self.assertNotEqual(first.staff_number, second.staff_number)
        with self.assertRaises(UserError):
            second.staff_number = first.staff_number
        self.assertIn(second, self.env["hr.employee"].search([("display_name", "ilike", second.staff_number)]))

    def test_only_an_hr_user_can_sync(self):
        self.assertEqual(self.call("/api/care/hr/employee", {"x_care_id": "n", "name": "N"}, password="wrong")[0], 401)
        status, body = self.call("/api/care/hr/employee", {"x_care_id": "n", "name": "N"}, "no-hr", "no-hr-secret-1")
        self.assertEqual(status, 403, body)

    def test_self_service(self):
        self.sync()
        status, body = self.call("/api/care/hr/self-service?x_care_id=nurse")
        self.assertEqual((status, body["employee"]["department"]), (200, "Ward 1"))
        self.assertEqual(self.call("/api/care/hr/self-service?x_care_id=nobody")[0], 404)

    def test_expiring_documents_are_announced_once(self):
        employee = self.env["hr.employee"].create({"name": "Nurse", "user_id": self.env.user.copy({"login": "nurse", "name": "Nurse"}).id})
        Document = self.env["care.staff.document"]
        Document.create({"employee_id": employee.id, "name": "Nursing Council", "expires_on": date.today() + timedelta(days=10)})
        Document.create({"employee_id": employee.id, "name": "HPR", "expires_on": date.today() + timedelta(days=90)})
        Document._remind_expiring()
        Document._remind_expiring()
        messages = self.env["mail.message"].search([("partner_ids", "in", employee.user_id.partner_id.ids), ("subject", "=", "A staff document is about to expire")])
        self.assertEqual(len(messages), 1)
        self.assertIn("Nursing Council", messages.body)
