from odoo import Command
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestCommission(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.doctor = cls._user("doctor")
        cls.other = cls._user("other")
        cls.scans = cls.env["product.category"].create({"name": "Scans"})
        cls.ct = cls.env["product.category"].create({"name": "CT", "parent_id": cls.scans.id})
        cls.scan = cls.env["product.product"].create({"name": "CT head", "categ_id": cls.ct.id, "taxes_id": False})
        cls.plan = cls.env["care.commission.plan"].create(
            {
                "name": "Plan",
                "date_from": "2026-01-01",
                "user_ids": [Command.set(cls.doctor.ids)],
                "rule_ids": [Command.create({"rate": 5}), Command.create({"categ_id": cls.scans.id, "rate": 10})],
            }
        )

    @classmethod
    def _user(cls, login):
        # Care's doctors are public users, not internal ones
        return cls.env["res.users"].create(
            {"name": login, "login": login, "group_ids": [Command.set(cls.env.ref("base.group_public").ids)]}
        )

    def _invoice(self, *lines, move_type="out_invoice", date="2026-02-01"):
        move = self.env["account.move"].create(
            {
                "move_type": move_type,
                "partner_id": self.partner_a.id,
                "invoice_user_id": False,
                "invoice_date": date,
                "invoice_line_ids": [
                    Command.create(
                        {"product_id": product.id, "price_unit": price, "commission_user_id": user.id, "tax_ids": False}
                    )
                    for product, price, user in lines
                ],
            }
        )
        move.action_post()
        self.env.flush_all()
        return self.env["care.commission.report"].search([("move_id", "=", move.id)])

    def test_each_line_pays_its_own_person_at_the_closest_rate(self):
        earned = self._invoice((self.scan, 1000, self.doctor), (self.product_a, 200, self.doctor), (self.scan, 1000, self.other))
        self.assertEqual(earned.user_id, self.doctor, "the plan doesn't cover the other doctor")
        self.assertEqual(sorted(earned.mapped("commission")), [10, 100])

    def test_a_credit_note_takes_the_commission_back(self):
        earned = self._invoice((self.scan, 1000, self.doctor), move_type="out_refund")
        self.assertEqual(earned.commission, -100)

    def test_nothing_is_earned_before_the_plan_starts(self):
        self.assertFalse(self._invoice((self.scan, 1000, self.doctor), date="2025-12-31"))
