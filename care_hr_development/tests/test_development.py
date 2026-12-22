from datetime import date, datetime, timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestDevelopment(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hr = new_test_user(cls.env, "hr.officer", groups="hr.group_hr_user")
        cls.head_user = new_test_user(cls.env, "head", groups="base.group_user")
        cls.nurse_user = new_test_user(cls.env, "nurse", groups="base.group_user")
        cls.ward = cls.env["hr.department"].create({"name": "Ward"})
        cls.head = cls.env["hr.employee"].create({"name": "Head", "user_id": cls.head_user.id})
        cls.nurse, cls.second = cls.env["hr.employee"].create(
            [{"name": "Nurse", "user_id": cls.nurse_user.id, "department_id": cls.ward.id, "parent_id": cls.head.id}, {"name": "Second", "department_id": cls.ward.id, "parent_id": cls.head.id}]
        )
        cls.course = cls.env["care.training.course"].create({"name": "Basic life support", "kind": "safety", "department_ids": cls.ward.ids, "valid_months": 12})

    def _appraisal(self):
        launch = self.env["care.appraisal.launch"].with_user(self.hr).create(
            {"date_from": "2026-01-01", "date_to": "2026-06-30", "due_on": "2026-07-15", "department_ids": self.ward.ids}
        )
        launch.action_start()
        self.assertEqual(launch.action_start()["domain"], [("id", "in", [])])
        return self.env["care.appraisal"].search([("employee_id", "=", self.nurse.id)])

    def _session(self, days=5, **values):
        start = datetime.now().replace(microsecond=0) + timedelta(days=days)
        return self.env["event.event"].with_user(self.hr).create(
            {"care_course_id": self.course.id, "date_begin": start, "date_end": start + timedelta(hours=2), "date_tz": "Asia/Kolkata", "care_trainer_id": self.head.id, **values}
        )

    def test_appraisal(self):
        appraisal = self._appraisal()
        self.assertEqual((len(appraisal.line_ids), appraisal.manager_id), (6, self.head))
        mine, review = appraisal.with_user(self.nurse_user), appraisal.with_user(self.head_user)
        self.assertEqual(self.env["care.appraisal"].with_user(self.nurse_user).search([]), appraisal)
        with self.assertRaises(UserError):
            mine.action_self_done()
        mine.line_ids.write({"self_rating": "5"})
        with self.assertRaises(AccessError):
            mine.line_ids.write({"manager_rating": "5"})
        with self.assertRaises(AccessError):
            mine.write({"state": "done"})
        mine.action_self_done()
        with self.assertRaises(AccessError):
            mine.line_ids.write({"self_rating": "4"})
        with self.assertRaises(AccessError):
            mine.action_manager_done()
        review.line_ids.write({"manager_rating": "3"})
        review.line_ids.filtered(lambda line: line.name == "Quality of work").manager_rating = "5"
        review.write({"goals": "Lead a shift", "training_ids": [(6, 0, self.course.ids)]})
        self.assertEqual(self.nurse._care_self_service()["appraisal"], None)
        self.assertFalse(any(mine.line_ids.mapped("manager_rating")) or mine.goals or mine.score)
        with self.assertRaises(AccessError):
            mine.line_ids.read(["manager_rating_private"])
        review.action_manager_done()
        self.assertAlmostEqual(appraisal.score, (3 * 5 + 8 * 3) / 11, 2)
        self.assertEqual(appraisal.self_score, 5)
        self.assertEqual((mine.goals, mine.line_ids[0].manager_rating), ("Lead a shift", "5"))
        mine.action_acknowledge()
        self.assertEqual(appraisal.state, "acknowledged")

    def test_who_is_due(self):
        self.assertEqual(self.course._due_employees(), self.nurse + self.second)
        old, recent = self._session(-500), self._session(-30)
        old._care_book(self.nurse)
        recent._care_book(self.second)
        (old + recent).registration_ids.action_set_done()
        self.assertEqual(self.course._due_employees(), self.nurse)
        self._session()._care_book(self.nurse)
        self.assertFalse(self.course._due_employees())

    def test_an_appraisal_asks_for_training(self):
        self.course.department_ids = False
        self.assertFalse(self.course._due_employees())
        appraisal = self._appraisal()
        appraisal.sudo().write({"training_ids": [(6, 0, self.course.ids)], "state": "done"})
        self.assertEqual(self.course._due_employees(), self.nurse)

    def test_session_from_invitation_to_report(self):
        test = self.env["survey.survey"].create(
            {
                "title": "BLS test", "access_mode": "token", "scoring_type": "scoring_with_answers", "scoring_success_min": 50,
                "question_and_page_ids": [(0, 0, {"title": "Rate of compressions", "question_type": "simple_choice", "suggested_answer_ids": [
                    (0, 0, {"value": "100 to 120", "is_correct": True, "answer_score": 1}), (0, 0, {"value": "60"})]})],
            }
        )
        self.course.test_id = test
        session = self._session()
        self.assertFalse(session.event_mail_ids)
        session.action_care_invite_due()
        self.assertEqual(session.registration_ids.care_employee_id, self.nurse + self.second)
        self.assertTrue(self._message("You're booked for a training"))
        self.assertEqual(self.nurse._care_self_service()["trainings"][0]["trainer"], "Head")
        with self.assertRaises(UserError):
            session.action_care_invite_due()

        session.date_begin = datetime.now() + timedelta(days=1)
        self.env["event.event"]._care_remind()
        self.env["event.event"]._care_remind()
        self.assertEqual(len(self._message("Training reminder")), 1)

        session.write({"date_begin": datetime.now() - timedelta(hours=3), "date_end": datetime.now() - timedelta(hours=1)})
        registration = session.registration_ids.filtered(lambda registration: registration.care_employee_id == self.nurse)
        registration.with_user(self.hr).action_set_done()
        self.assertIn("Basic life support", self.nurse.resume_line_ids.mapped("name"))
        self.assertEqual({form["title"] for form in self.nurse._care_self_service()["forms"]}, {"BLS test", "Training feedback"})
        registration.sudo().care_test_id._save_lines(test.question_ids, test.question_ids.suggested_answer_ids[0].id)
        registration.sudo().care_test_id._mark_done()
        for question, value in zip(registration.care_feedback_id.survey_id.question_ids, (4, 4, ""), strict=True):
            registration.sudo().care_feedback_id._save_lines(question, value)
        registration.sudo().care_feedback_id._mark_done()
        self.assertEqual((registration.care_test_state, registration.care_test_score, registration.care_feedback_score), ("passed", 100, 80))
        self.env.flush_all()
        rows = self.env["care.training.report"].with_user(self.hr).search([("event_id", "=", session.id)])
        self.assertEqual((sum(rows.mapped("invited")), sum(rows.mapped("attended")), rows.department_id), (2, 1, self.ward))
        self.assertEqual(rows.filtered("attended").feedback_score, 80)

    def test_seats(self):
        session = self._session(seats_limited=True, seats_max=1)
        session.action_care_invite_due()
        self.assertEqual(len(session.registration_ids), 1)

    def _message(self, subject):
        return self.env["mail.message"].search([("partner_ids", "in", self.nurse_user.partner_id.ids), ("subject", "=", subject)])
