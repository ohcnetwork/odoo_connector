import base64
from datetime import date, timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestLifecycle(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hr = new_test_user(cls.env, "hr.officer", groups="hr.group_hr_manager,hr_recruitment.group_hr_recruitment_manager")
        cls.head_user = new_test_user(cls.env, "head", groups="base.group_user")
        cls.nurse_user = new_test_user(cls.env, "nurse", groups="base.group_user")
        cls.ward = cls.env["hr.department"].create({"name": "Ward"})
        cls.head = cls.env["hr.employee"].create({"name": "Head", "user_id": cls.head_user.id})
        cls.job = cls.env["hr.job"].create({"name": "Staff Nurse", "department_id": cls.ward.id, "no_of_recruitment": 0})
        cls.nurse = cls.env["hr.employee"].create(
            {"name": "Nurse", "user_id": cls.nurse_user.id, "department_id": cls.ward.id, "parent_id": cls.head.id, "job_id": cls.job.id}
        )

    def _finish(self, checklist, skip=()):
        for step in checklist.step_ids.filtered(lambda step: step.mandatory and step.name not in skip):
            if step.needs_document:
                step.document = base64.b64encode(b"scan")
            if not step.survey_id:
                step.action_done()

    def test_requisition_opens_positions_once_approved(self):
        requisition = self.env["care.job.requisition"].with_user(self.head_user).create({"job_id": self.job.id, "count": 2, "reason": "New ward", "state": "approved"})
        self.assertEqual(requisition.state, "draft")
        requisition.action_submit()
        with self.assertRaises(AccessError):
            requisition.action_approve()
        requisition.with_user(self.hr).action_approve()
        self.assertEqual((requisition.state, self.job.no_of_recruitment), ("approved", 2))

    def test_nobody_is_hired_before_the_checks(self):
        applicant = self.env["hr.applicant"].with_user(self.hr).create({"partner_name": "Asha", "job_id": self.job.id, "email_from": "asha@example.com"})
        checklist = applicant.care_checklist_ids
        self.assertEqual(len(checklist.step_ids), 6)
        hired = self.env["hr.recruitment.stage"].search([("hired_stage", "=", True)], limit=1)
        with self.assertRaisesRegex(UserError, "Verify background"):
            applicant.stage_id = hired
        with self.assertRaisesRegex(UserError, "Verify background"):
            applicant.create_employee_from_applicant()
        with self.assertRaisesRegex(UserError, "Attach the document"):
            checklist.step_ids.filtered("needs_document")[0].action_done()
        self._finish(checklist)
        applicant.stage_id = hired
        applicant.create_employee_from_applicant()
        self.assertEqual(checklist.state, "done")
        self.assertEqual(applicant.employee_id.care_checklist_ids.kind, "induction")

    def test_induction_with_feedback(self):
        induction = self.nurse.care_checklist_ids
        mine = induction.step_ids.filtered(lambda step: step.user_id == self.nurse_user)
        self.assertEqual(len(mine), 2)
        self.assertEqual(induction.step_ids.filtered(lambda step: step.user_id == self.head_user).mapped("done"), [False, False])
        self.assertEqual(self.env["care.checklist.step"].with_user(self.nurse_user).search([]), mine)
        self.assertEqual(len(self.nurse._care_self_service()["steps"]), 2)
        mine[0].with_user(self.nurse_user).action_done()
        with self.assertRaises(AccessError):
            mine[1].with_user(self.nurse_user).write({"done": True})
        with self.assertRaises(AccessError):
            induction.step_ids.filtered(lambda step: step.user_id == self.head_user)[0].with_user(self.nurse_user).action_done()
        with self.assertRaisesRegex(UserError, "form has to be filled"):
            mine[1].with_user(self.nurse_user).action_done()

        mine[1].with_user(self.nurse_user).action_open_form()
        answer = mine[1].answer_id
        self.assertEqual(answer.partner_id, self.nurse_user.partner_id)
        for question, value in zip(answer.survey_id.question_ids, (4, 5, "More time in the ward"), strict=True):
            answer._save_lines(question, value)
        answer._mark_done()
        self.assertTrue(mine[1].done)
        self.assertEqual(induction.feedback_score, 90)
        self._finish(induction)
        self.assertTrue(induction.is_ready)
        with self.assertRaises(AccessError):
            induction.with_user(self.nurse_user).action_complete()
        induction.with_user(self.hr).action_complete()
        self.assertEqual(induction.state, "done")

    def test_exit(self):
        action = self.nurse.with_user(self.hr).action_care_exit()
        checklist = self.env["care.checklist"].with_user(self.hr).browse(action["res_id"])
        today = date.today()
        handover = checklist.step_ids.filtered(lambda step: step.name.startswith("Hand over"))
        checklist.date = today + timedelta(days=10)
        self.assertEqual(handover.due_on, today + timedelta(days=7))
        checklist.date = today
        self._finish(checklist, skip=["Return ID card, keys and equipment"])
        with self.assertRaisesRegex(UserError, "Return ID card"):
            checklist.action_complete()
        self._finish(checklist)
        with self.assertRaisesRegex(UserError, "reason for leaving"):
            checklist.action_complete()
        checklist.departure_reason_id = self.env["hr.departure.reason"].search([], limit=1)
        checklist.action_complete()
        self.assertFalse(self.nurse.active)
        self.assertFalse(self.nurse_user.active)
        self.assertEqual(self.nurse.departure_date, today)

    def test_the_specific_rule_goes_first(self):
        special = self.env["care.checklist.template"].create({"name": "Nurses", "kind": "exit", "sequence": 1, "job_ids": self.job.ids, "step_ids": [(0, 0, {"name": "Return the drug cupboard key"})]})
        Template = self.env["care.checklist.template"]
        self.assertEqual(Template._for("exit", self.job, self.ward, self.env.company), special)
        self.assertEqual(Template._for("exit", self.env["hr.job"], self.ward, self.env.company), self.env.ref("care_hr_lifecycle.template_exit"))

    def test_reminders(self):
        self.nurse.care_checklist_ids.step_ids.due_on = date.today()
        self.env["care.checklist.step"]._remind_overdue()
        self.assertTrue(self.env["mail.message"].search([("partner_ids", "in", self.head_user.partner_id.ids), ("subject", "=", "These steps are due")]))
