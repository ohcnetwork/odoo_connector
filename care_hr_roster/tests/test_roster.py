from datetime import date, datetime, timedelta

from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

MONDAY = date(2026, 10, 5)


@tagged("post_install", "-at_install")
@freeze_time("2026-10-01 06:00:00")
class TestRoster(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.resource_calendar_id.tz = "Asia/Kolkata"
        cls.morning, cls.evening, cls.night = (cls.env.ref(f"care_hr_roster.shift_{name}") for name in ("morning", "evening", "night"))
        cls.rule = cls.env.ref("care_hr_roster.duty_rule_default")
        cls.head_user = new_test_user(cls.env, "head.nurse", groups="base.group_user")
        cls.ward = cls.env["hr.department"].create({"name": "Ward 1", "x_care_id": "ward-1"})
        cls.head = cls.env["hr.employee"].create({"name": "Head Nurse", "user_id": cls.head_user.id})
        cls.ward.manager_id = cls.head
        cls.users = [new_test_user(cls.env, f"nurse.{number}", groups="base.group_user") for number in range(6)]
        cls.nurses = cls.env["hr.employee"].create(
            [{"name": f"Nurse {number}", "user_id": user.id, "department_id": cls.ward.id} for number, user in enumerate(cls.users)]
        )

    def _shift(self, employee, day=0, shift_type=None, **values):
        return self.env["care.shift"].create(
            {"employee_id": employee.id, "department_id": self.ward.id, "date": MONDAY + timedelta(days=day), "shift_type_id": (shift_type or self.morning).id, **values}
        )

    def _generate(self, user=None, **values):
        wizard = self.env["care.roster.generate"].with_user(user or self.env.user).create(
            {"department_id": self.ward.id, "date_from": MONDAY, "date_to": MONDAY + timedelta(days=6), **values}
        )
        wizard.action_generate()
        return self.env["care.shift"].search([("department_id", "=", self.ward.id)])

    def _messages(self, user, subject):
        return self.env["mail.message"].search([("partner_ids", "in", user.partner_id.ids), ("subject", "=", subject)])

    def test_times_follow_the_hospital_timezone(self):
        shift = self._shift(self.nurses[0], shift_type=self.night)
        self.assertEqual((shift.start, shift.end), (datetime(2026, 10, 5, 15, 30), datetime(2026, 10, 6, 1, 30)))
        self.assertEqual(shift.hours, 9)

    def test_rules(self):
        nurse = self.nurses[0]
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._shift(nurse)
            self._shift(nurse)
        self._shift(nurse, 0, self.night)
        after_night = self._shift(nurse, 1, self.evening)
        self.assertEqual(after_night.problem, "Only 7.0 hours of rest")
        with self.assertRaisesRegex(UserError, "Only 7.0 hours of rest"):
            after_night.action_publish()
        self.rule.enforce = "warn"
        after_night.invalidate_recordset()
        after_night.action_publish()
        self.assertEqual(after_night.state, "published")

    def test_days_nights_and_hours_in_a_row(self):
        nurse, other = self.nurses[:2]
        week = [self._shift(nurse, day) for day in range(7)]
        self.assertIn("7 days in a row", week[-1].problem)
        nights = [self._shift(other, day, self.night) for day in range(5)]
        self.assertIn("5 nights in a row", nights[-1].problem)
        self.rule.max_week_hours = 40
        nights[-1].invalidate_recordset()
        self.assertIn("45.0 hours in the week", nights[-1].problem)
        self.rule.max_overtime_hours = 5
        nights[-1].invalidate_recordset()
        self.assertNotIn("hours in the week", nights[-1].problem)

    def test_a_department_rule_wins(self):
        self.env["care.duty.rule"].create({"name": "Ward", "department_id": self.ward.id, "min_rest_hours": 6})
        self._shift(self.nurses[0], 0, self.night)
        self.assertFalse(self._shift(self.nurses[0], 1, self.evening).problem)

    def test_generated_roster(self):
        icu = self.env["hr.job"].create({"name": "Senior Nurse"})
        self.nurses[0].job_id = icu
        Need = self.env["care.staffing.need"]
        Need.create({"department_id": self.ward.id, "shift_type_id": self.morning.id, "minimum": 2})
        Need.create({"department_id": self.ward.id, "shift_type_id": self.night.id, "minimum": 1})
        Need.create({"department_id": self.ward.id, "shift_type_id": self.evening.id, "minimum": 1, "weekday": "2", "job_id": icu.id})
        self.env["care.shift.preference"].create({"employee_id": self.nurses[1].id, "kind": "off", "weekday": "0"})
        leave_type = self.env["hr.leave.type"].create({"name": "Casual", "requires_allocation": False})
        self.env["hr.leave"].create(
            {"employee_id": self.nurses[2].id, "holiday_status_id": leave_type.id, "request_date_from": MONDAY, "request_date_to": MONDAY + timedelta(days=2)}
        )._action_validate()

        shifts = self._generate(self.head_user)
        self.assertEqual(len(shifts), 7 * 3 + 1)
        self.assertFalse(shifts.filtered(lambda shift: not shift.employee_id))
        self.assertFalse(shifts.filtered("problem"))
        self.assertEqual(shifts.filtered(lambda shift: shift.shift_type_id == self.evening).employee_id, self.nurses[0])
        self.assertNotIn(self.nurses[1], shifts.filtered(lambda shift: shift.date == MONDAY).employee_id)
        self.assertGreater(min(shifts.filtered(lambda shift: shift.employee_id == self.nurses[2]).mapped("date")), MONDAY + timedelta(days=2))
        hours = [sum(shifts.filtered(lambda shift, nurse=nurse: shift.employee_id == nurse).mapped("hours")) for nurse in self.nurses]
        self.assertLess(max(hours) - min(hours), 20)
        self.assertEqual(self._generate(self.head_user), shifts)  # nothing left to fill

    def test_shifts_nobody_can_take_stay_open(self):
        self.env["care.staffing.need"].create({"department_id": self.ward.id, "shift_type_id": self.night.id, "minimum": 7})
        shifts = self._generate(date_to=MONDAY)
        self.assertEqual((len(shifts), len(shifts.filtered("employee_id"))), (7, 6))

    def test_only_a_roster_manager_generates(self):
        self.env["care.staffing.need"].create({"department_id": self.ward.id, "shift_type_id": self.morning.id})
        with self.assertRaises(AccessError):
            self._generate(self.users[0])
        with self.assertRaises(AccessError):
            self.env["care.shift"].with_user(self.users[0]).create({"department_id": self.ward.id, "shift_type_id": self.morning.id, "date": MONDAY, "employee_id": self.nurses[0].id})

    def test_publishing_shows_and_tells_staff(self):
        shift = self._shift(self.nurses[0])
        Shift = self.env["care.shift"]
        self.assertFalse(Shift.with_user(self.users[0]).search([]))
        self.assertEqual(self.nurses[0]._care_self_service()["shifts"], [])
        shift.with_user(self.head_user).action_publish()
        self.assertEqual(Shift.with_user(self.users[0]).search([]), shift)
        self.assertIn("Mon 05 Oct 2026: Morning, 07:00 to 14:00, Ward 1", self._messages(self.users[0], "Your shifts have been published").body)
        self.assertEqual(self.nurses[0]._care_self_service()["shifts"][0]["start"], "2026-10-05T01:30:00Z")
        shift.shift_type_id = self.evening
        self.assertTrue(self._messages(self.users[0], "Your shift has changed"))
        with self.assertRaises(UserError):
            shift.unlink()

    def test_swap(self):
        mine, theirs = self._shift(self.nurses[0], 0), self._shift(self.nurses[1], 1, self.evening)
        (mine + theirs).action_publish()
        Swap = self.env["care.shift.swap"]
        request = Swap.with_user(self.users[0]).create(
            {"kind": "swap", "shift_id": mine.id, "colleague_id": self.nurses[1].id, "colleague_shift_id": theirs.id, "reason": "Exam"}
        )
        request.action_submit()
        self.assertEqual(request.state, "colleague")
        self.assertTrue(self._messages(self.users[1], "nurse.0 asks to change shifts with you") or self._messages(self.users[1], "Nurse 0 asks to change shifts with you"))
        with self.assertRaises(AccessError):
            request.action_accept()
        with self.assertRaises(AccessError):
            request.write({"state": "approved"})
        self.assertFalse(Swap.with_user(self.users[3]).search([]))
        request.with_user(self.users[1]).action_accept()
        with self.assertRaises(AccessError):
            request.with_user(self.users[1]).action_approve()
        request.with_user(self.head_user).action_approve()
        self.assertEqual((mine.employee_id, theirs.employee_id), (self.nurses[1], self.nurses[0]))
        self.assertEqual((request.state, request.decided_by_id), ("approved", self.head_user))
        self.assertTrue(self._messages(self.users[0], "The shift change was approved"))

    def test_a_request_stays_with_who_made_it(self):
        shift = self._shift(self.nurses[0], 0)
        shift.action_publish()
        Swap = self.env["care.shift.swap"]
        request = Swap.with_user(self.users[0]).create({"kind": "drop", "shift_id": shift.id, "reason": "Exam"})
        request.action_submit()
        shift.employee_id = self.nurses[1]
        self.assertEqual(request.sudo().employee_id, self.nurses[0])
        with self.assertRaisesRegex(UserError, "roster has changed"):
            request.with_user(self.head_user).action_approve()
        self.assertEqual(shift.employee_id, self.nurses[1])
        with self.assertRaises(AccessError):
            Swap.with_user(self.users[0]).create({"kind": "drop", "shift_id": shift.id, "employee_id": self.nurses[0].id, "reason": "Not mine"})

    def test_a_change_that_breaks_the_rules_is_not_approved(self):
        night, mine = self._shift(self.nurses[1], 0, self.night), self._shift(self.nurses[0], 1, self.evening)
        (night + mine).action_publish()
        request = self.env["care.shift.swap"].with_user(self.users[0]).create(
            {"kind": "give", "shift_id": mine.id, "colleague_id": self.nurses[1].id, "reason": "Travel"}
        )
        request.action_submit()
        request.with_user(self.users[1]).action_accept()
        with self.assertRaisesRegex(UserError, "hours of rest"), self.cr.savepoint():
            request.with_user(self.head_user).action_approve()
        self.assertEqual(mine.employee_id, self.nurses[0])
        with self.assertRaises(AccessError):
            self.env["care.shift.swap"].with_user(self.users[3]).create({"kind": "drop", "shift_id": mine.id, "reason": "Not mine"})

    def test_attendance_against_the_roster(self):
        present, late, absent = (self._shift(nurse) for nurse in self.nurses[:3])
        Attendance = self.env["hr.attendance"]
        with freeze_time("2026-10-05 12:00:00"):
            Attendance.create({"employee_id": self.nurses[0].id, "check_in": "2026-10-05 01:25:00", "check_out": "2026-10-05 08:30:00"})
            Attendance.create({"employee_id": self.nurses[1].id, "check_in": "2026-10-05 02:30:00", "check_out": "2026-10-05 08:30:00"})
            self.assertEqual([shift.attendance for shift in (present, late, absent)], ["present", "late", "absent"])
            self.assertAlmostEqual(late.actual_hours, 6)

    def test_forecast_follows_workload_and_ratio(self):
        need = self.env["care.staffing.need"].create(
            {"department_id": self.ward.id, "shift_type_id": self.morning.id, "minimum": 1, "patients_per_staff": 6}
        )
        today = date(2026, 10, 1)
        self.env["care.workload"].create(
            [
                {"department_id": self.ward.id, "date": today - timedelta(days=back), "patients": 24 if (today - timedelta(days=back)).weekday() == 0 else 12}
                for back in range(1, 57)
            ]
        )
        self._shift(self.nurses[0])
        self.env["care.staffing.forecast"]._refresh()
        forecast = self.env["care.staffing.forecast"].search([("need_id", "=", need.id)])
        self.assertEqual(len(forecast), 28)
        monday = forecast.filtered(lambda line: line.date == MONDAY)
        self.assertEqual((monday.expected_patients, monday.staff_needed, monday.staff_planned, monday.shortfall), (24, 4, 1, 3))
        self.assertEqual(forecast.filtered(lambda line: line.date == MONDAY + timedelta(days=1)).staff_needed, 2)
        self.assertEqual(len(self._generate(date_to=MONDAY)), 4)

    def test_announcements(self):
        other = self.env["hr.employee"].create({"name": "Clerk", "user_id": new_test_user(self.env, "clerk").id, "department_id": self.env["hr.department"].create({"name": "Office"}).id})
        notice = self.env["care.staff.announcement"].create({"name": "Fire drill", "body": "<p>At noon</p>", "department_ids": self.ward.ids})
        Notice = self.env["care.staff.announcement"]
        self.assertFalse(Notice.with_user(self.users[0]).search([]))
        notice.action_publish()
        self.assertEqual(notice.recipient_count, 6)
        self.assertEqual(Notice.with_user(self.users[0]).search([]), notice)
        self.assertFalse(Notice.with_user(other.user_id).search([]))
        self.assertEqual(self.nurses[0]._care_self_service()["announcements"][0]["title"], "Fire drill")
        self.assertEqual(other._care_self_service()["announcements"], [])

    def test_printed_roster(self):
        shifts = self._shift(self.nurses[0]) + self._shift(self.nurses[1], 1, self.night)
        html, _type = self.env["ir.actions.report"]._render_qweb_html("care_hr_roster.roster_document", shifts.ids)
        self.assertIn(b"Ward 1", html)
        self.assertIn(self.nurses[0].staff_number.encode(), html)
