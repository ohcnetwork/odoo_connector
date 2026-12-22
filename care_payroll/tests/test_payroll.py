import base64
from datetime import date, datetime

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestPayroll(AccountTestInvoicingCommon, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids += (
            cls.env.ref("hr.group_hr_manager") + cls.env.ref("payroll.group_payroll_manager")
            + cls.env.ref("hr_holidays.group_hr_holidays_manager") + cls.env.ref("hr_attendance.group_hr_attendance_manager")
        )
        cls.company = cls.env.company
        cls.company._care_payroll_set_accounts()
        cls.structure = cls.env.ref("care_payroll.structure_india")
        cls.calendar = cls.env["resource.calendar"].create({"name": "40 hours", "company_id": cls.company.id, "tz": "UTC"})
        cls.user = new_test_user(cls.env, "nurse.anita", groups="base.group_user", company_id=cls.company.id)
        cls.anita = cls._employee("Anita", 20000, user_id=cls.user.id, care_professional_tax=200, care_uan="100200300400")

    @classmethod
    def _employee(cls, name, wage, start=date(2026, 1, 1), **values):
        return cls.env["hr.employee"].create(
            {
                "name": name, "company_id": cls.company.id, "wage": wage, "struct_id": cls.structure.id,
                "resource_calendar_id": cls.calendar.id, "tz": "UTC", "date_version": start, "contract_date_start": start,
                "work_email": f"{name.lower()}@example.com", **values,
            }
        )

    def _batch(self, employees):
        """October 2026 has 22 working days."""
        run = self.env["hr.payslip.run"].create({"name": "October", "date_start": "2026-10-01", "date_end": "2026-10-31"})
        self.env["hr.payslip.employees"].with_context(active_id=run.id).create({"employee_ids": employees.ids}).compute_sheet()
        return run

    def _total(self, slip):
        totals = {}
        for line in slip.line_ids:
            totals[line.code] = totals.get(line.code, 0) + line.total
        return totals

    def test_full_month(self):
        slip = self._batch(self.anita).slip_ids
        total = self._total(slip)
        self.assertEqual((total["BASIC"], total["HRA"], total["SPECIAL"], total["GROSS"]), (10000, 4000, 6000, 20000))
        self.assertEqual((total["PF"], total["ESI"], total["PT"], total["NET"]), (-1200, -150, -200, 18450))
        self.assertEqual((total["PF_ER"], total["ESI_ER"]), (1200, 650))
        self.assertEqual((slip.care_gross, slip.care_deductions, slip.care_net), (20000, 1550, 18450))

    def test_ceilings(self):
        slip = self._batch(self._employee("Doctor", 100000)).slip_ids
        total = self._total(slip)
        self.assertEqual(total["PF"], -3000)  # 12% of the 25,000 ceiling, not of 50,000
        self.assertNotIn("ESI", total)

    def test_unpaid_leave_and_approved_overtime(self):
        unpaid = self.env["hr.leave.type"].create({"name": "Loss of pay", "unpaid": True, "requires_allocation": False})
        paid = self.env["hr.leave.type"].create({"name": "Casual", "requires_allocation": False})
        for leave_type, first, last in ((unpaid, 5, 6), (paid, 12, 12)):
            self.env["hr.leave"].create(
                {
                    "employee_id": self.anita.id, "holiday_status_id": leave_type.id,
                    "request_date_from": date(2026, 10, first), "request_date_to": date(2026, 10, last),
                }
            )._action_validate()
        for day, hours, status in ((20, 4, "approved"), (21, 3, "to_approve")):
            self.env["hr.attendance.overtime.line"].create(
                {
                    "employee_id": self.anita.id, "date": date(2026, 10, day), "duration": hours, "manual_duration": hours,
                    "status": status, "time_start": datetime(2026, 10, day, 18), "time_stop": datetime(2026, 10, day, 22),
                }
            )
        total = self._total(self._batch(self.anita).slip_ids)
        self.assertAlmostEqual(total["BASIC"], 10000 * 20 / 22, 2)
        self.assertAlmostEqual(total["OT"], 4 * 2 * 20000 / 176, 2)
        self.assertAlmostEqual(total["GROSS"], 20000 * 20 / 22 + 4 * 2 * 20000 / 176, 2)

    def test_joining_leaving_and_a_raise(self):
        joiner = self._employee("Joiner", 22000, date(2026, 10, 19))
        leaver = self._employee("Leaver", 22000, contract_date_end=date(2026, 10, 9))
        raised = self._employee("Raised", 22000, care_professional_tax=200)
        raised.create_version({"date_version": date(2026, 10, 19), "wage": 44000})
        self.env.invalidate_all()  # Odoo doesn't recompute the end date of the older version in the same transaction
        gross = {slip.employee_id: slip for slip in self._batch(joiner + leaver + raised).slip_ids}
        self.assertAlmostEqual(gross[joiner].care_gross, 10000, 2)
        self.assertAlmostEqual(gross[leaver].care_gross, 7000, 2)
        self.assertAlmostEqual(gross[raised].care_gross, 12000 + 20000, 2)
        total = self._total(gross[raised])
        self.assertAlmostEqual(total["PT"], -200, 2)
        self.assertAlmostEqual(total["NET"], 32000 - 200 - 720 - 1200, 2)

    def test_bonus_and_recovery(self):
        slip = self._batch(self.anita).slip_ids
        slip.input_line_ids.filtered(lambda line: line.code == "BONUS").amount = 1000
        slip.input_line_ids.filtered(lambda line: line.code == "OTHER_DED").amount = 500
        slip.compute_sheet()
        total = self._total(slip)
        self.assertEqual((total["GROSS"], total["OTHER_DED"]), (21000, -500))

    def test_confirming_posts_a_balanced_entry_per_employee(self):
        run = self._batch(self.anita)
        run.action_care_confirm()
        move = run.slip_ids.move_id
        self.assertEqual(move.state, "posted")
        balance = {line.name: line.balance for line in move.line_ids}
        self.assertEqual(balance["Gross Salary"], 20000)
        self.assertEqual(balance["Net Pay"], -18450)
        self.assertEqual(balance["Provident Fund"], -1200)
        self.assertNotIn("Adjustment Entry", balance)
        self.assertEqual(move.line_ids.filtered(lambda line: line.name == "Net Pay").partner_id, self.anita.work_contact_id)

    def test_pf_return(self):
        run = self._batch(self.anita + self._employee("Doctor", 100000))
        run.action_care_confirm()
        with self.assertRaisesRegex(UserError, "Doctor"):
            run.action_care_ecr()
        run.slip_ids.employee_id.filtered(lambda employee: employee.name == "Doctor").care_uan = "100200300401"
        run.action_care_ecr()
        self.assertEqual(
            base64.b64decode(run.care_ecr_file).decode().split("\n"),
            [
                "100200300400#~#ANITA#~#20000#~#10000#~#10000#~#10000#~#1200#~#833#~#367#~#0#~#0",
                "100200300401#~#DOCTOR#~#100000#~#25000#~#15000#~#25000#~#3000#~#1250#~#1750#~#0#~#0",
            ],
        )

    def test_pf_return_with_a_raise(self):
        raised = self._employee("Raised", 22000, care_uan="100200300402")
        raised.create_version({"date_version": date(2026, 10, 19), "wage": 100000})
        self.env.invalidate_all()
        run = self._batch(raised)
        run.action_care_confirm()
        run.action_care_ecr()
        epf_wages, pf = (int(base64.b64decode(run.care_ecr_file).decode().split("#~#")[column]) for column in (3, 6))
        # 6,000 basic before the raise, and after it 10 of 22 days of the 25,000 ceiling
        self.assertEqual((epf_wages, pf), (17364, 2084))
        self.assertEqual(-round(self._total(run.slip_ids)["PF"]), pf)

    def test_staff_see_only_their_own_confirmed_payslips(self):
        run = self._batch(self.anita + self._employee("Doctor", 100000))
        mine = run.slip_ids.filtered(lambda slip: slip.employee_id == self.anita)
        other = run.slip_ids - mine
        Payslip = self.env["hr.payslip"].with_user(self.user)
        self.assertFalse(Payslip.search([]))
        run.action_care_confirm()
        self.assertEqual(Payslip.search([]), mine)
        self.assertEqual(mine.with_user(self.user).care_net, 18450)
        with self.assertRaises(AccessError):
            other.with_user(self.user).read(["care_net"])
        self.user.password = "nurse.anita.password"
        self.authenticate("nurse.anita", "nurse.anita.password")
        self.assertEqual(self.url_open(f"/care/payslip/{mine.id}.pdf").status_code, 200)
        self.assertEqual(self.url_open(f"/care/payslip/{other.id}.pdf").status_code, 404)

    def test_emailing(self):
        run = self._batch(self.anita)
        with self.assertRaises(UserError):
            run.action_care_email()
        run.action_care_confirm()
        run.action_care_email()
        mail = self.env["mail.mail"].search([("subject", "=", "Your payslip for October 2026")])
        self.assertEqual(mail.email_to or mail.recipient_ids.email, "anita@example.com")
        self.assertEqual(mail.attachment_ids.name, "Payslip October 2026.pdf")
        self.assertTrue(run.slip_ids.care_emailed_on)

    def test_self_service_lists_confirmed_payslips(self):
        run = self._batch(self.anita)
        self.assertEqual(self.anita._care_self_service()["payslips"], [])
        run.action_care_confirm()
        self.assertEqual(self.anita._care_self_service()["payslips"][0]["net"], 18450)
