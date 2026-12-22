import base64
import hashlib
import hmac
import json
from datetime import date, timedelta
from unittest.mock import patch

import requests

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


class Answer:
    def __init__(self, status_code=200, **data):
        self.status_code, self.ok, self.data = status_code, status_code < 400, data

    def json(self):
        return self.data


@tagged("post_install", "-at_install")
class TestVendor(AccountTestInvoicingCommon, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.vendor = cls.env["res.partner"].create({"name": "MedSupply", "email": "bills@medsupply.example", "phone": "+919876543210", "care_payment_mode": "neft"})
        cls.bank = cls.env["res.partner.bank"].create({"acc_number": "001122334455", "care_ifsc": "HDFC0001234", "partner_id": cls.vendor.id})
        cls.clerk = new_test_user(cls.env, "clerk", groups="account.group_account_invoice", company_id=cls.company.id)
        cls.today = date.today()
        # The scheduled job keeps each payment as it goes, which a test can't do
        cls.startClassPatcher(patch.object(type(cls.env["ir.cron"]), "_commit_progress", lambda *args, **kwargs: 0))

    def _bill(self, ref="B-1", amount=1000, post=True, **line):
        bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice", "partner_id": self.vendor.id, "ref": ref, "invoice_date": self.today, "invoice_date_due": self.today + timedelta(days=10),
                "invoice_line_ids": [(0, 0, {"product_id": self.product_a.id, "quantity": 1, "price_unit": amount, "tax_ids": False, **line})],
            }
        )
        # Payment terms set the due date again
        bill.invoice_payment_term_id = False
        bill.invoice_date_due = self.today + timedelta(days=10)
        if post:
            bill.action_post()
        return bill

    def _approved(self, **values):
        payment = self._bill().care_payment_ids
        payment.write(values)
        payment.action_approve()
        return payment

    def test_bill_rules(self):
        self._bill("B-1")
        with self.assertRaisesRegex(UserError, "already entered"):
            self._bill("b-1")
        self._bill("B_1")  # an underscore isn't a wildcard
        self.env["care.bill.rule"].search([]).write({"action": "block"})
        big = self._bill("B-2", 200000, post=False)
        self.assertIn("Needs approval", big.care_bill_problems)
        with self.assertRaisesRegex(UserError, "Needs approval"):
            big.action_post()
        with self.assertRaises(AccessError):
            big.with_user(self.clerk).action_care_approve()
        with self.assertRaises(AccessError):
            big.with_user(self.clerk).write({"care_approved_by_id": self.clerk.id, "care_approved_amount": big.amount_total})
        big.action_care_approve()
        big.invoice_line_ids.price_unit = 300000
        with self.assertRaisesRegex(UserError, "Needs approval"):
            big.action_post()
        big.action_care_approve()
        big.action_post()

    def test_quantity_against_the_order(self):
        rule = self.env.ref("care_vendor_payments.rule_quantity")
        rule.action = "block"
        order = {"x_order_reference": "PO-7", "x_ordered_qty": 10}
        self._bill("B-1", 10, quantity=6, **order)
        with self.assertRaisesRegex(UserError, "11 billed, 10 ordered"):
            self._bill("B-2", 10, quantity=5, **order)
        rule.tolerance = 10
        self._bill("B-3", 10, quantity=5, **order)

    def test_schedules(self):
        bill = self._bill()
        self.assertEqual(bill.care_payment_ids.date, self.today + timedelta(days=10))
        self.vendor.write({"care_schedule": "days", "care_schedule_days": 3})
        self.assertEqual(self.vendor._care_payment_date(bill), self.today + timedelta(days=3))
        self.vendor.write({"care_schedule": "weekly", "care_schedule_weekday": "4"})
        friday = self.vendor._care_payment_date(bill)
        self.assertTrue(friday.weekday() == 4 and 0 <= (friday - bill.invoice_date_due).days < 7)
        self.vendor.write({"care_schedule": "monthly", "care_schedule_day": 31})
        payday = self.vendor._care_payment_date(bill)
        self.assertEqual((payday + timedelta(days=1)).day, 1)
        with self.assertRaises(ValidationError):
            self.env["care.vendor.payment"].create({"move_id": bill.id, "amount": 1, "date": self.today})

    def test_payment_by_hand(self):
        payment = self._bill().care_payment_ids
        with self.assertRaises(AccessError):
            payment.with_user(self.clerk).action_approve()
        with self.assertRaises(UserError):
            payment.action_pay()
        payment.action_approve()
        with self.assertRaises(UserError):
            payment.with_user(self.clerk).amount = 5
        with self.assertRaises(AccessError):
            payment.with_user(self.clerk).state = "paid"
        payment.with_user(self.clerk).action_pay()
        self.assertEqual(payment.state, "processing")
        with self.assertRaisesRegex(UserError, "Enter the UTR"):
            payment.with_user(self.clerk).action_mark_paid()
        payment.with_user(self.clerk).reference = "HDFCN52026"
        payment.with_user(self.clerk).action_mark_paid()
        self.assertEqual((payment.state, payment.move_id.amount_residual), ("paid", 0))
        self.assertEqual(payment.payment_id.memo, "B-1, NEFT #HDFCN52026")

    def test_what_is_missing(self):
        payment = self._bill().care_payment_ids
        payment.mode = "rtgs"
        with self.assertRaisesRegex(UserError, "RTGS starts"):
            payment.action_approve()
        payment.mode = "upi"
        with self.assertRaisesRegex(UserError, "UPI ID"):
            payment.action_approve()
        with self.assertRaises(ValidationError):
            self.bank.care_ifsc = "HDFC1234"

    def test_schedule_pays_only_what_is_due(self):
        self.company.care_payout_gateway = "test"
        due, later = self._approved(date=self.today), self._bill("B-2").care_payment_ids
        later.action_approve()
        self.env["care.vendor.payment"]._run_schedule()
        self.assertEqual((due.state, later.state), ("paid", "approved"))
        self.assertTrue(due.reference.startswith("TEST"))

    def test_a_bill_paid_elsewhere_is_not_paid_again(self):
        self.company.care_payout_gateway = "test"
        payment = self._approved()
        self.env["account.payment.register"].with_context(active_model="account.move", active_ids=payment.move_id.ids).create({})._create_payments()
        payment.action_pay()
        self.assertEqual(payment.state, "failed")
        self.assertIn("already have been paid", payment.error)

    def _razorpayx(self):
        self.company.write({"care_payout_gateway": "razorpayx", "care_razorpayx_account": "7878", "care_razorpayx_key": "key", "care_razorpayx_secret": "secret", "care_razorpayx_webhook_secret": "hook"})

    def test_razorpayx(self):
        self._razorpayx()
        payment = self._approved()
        with patch.object(requests, "request", side_effect=requests.Timeout) as call:
            payment.action_pay()
            self.assertEqual((payment.state, payment.gateway_id), ("processing", False))
            first = call.call_args
        body = first.kwargs["json"]
        self.assertEqual((body["amount"], body["mode"], body["fund_account"]["bank_account"]["ifsc"]), (100000, "NEFT", "HDFC0001234"))
        with patch.object(requests, "request", return_value=Answer(id="pout_1", status="processing", utr=None)) as call:
            self.env["care.vendor.payment"]._run_schedule()
            self.assertEqual(call.call_args.kwargs["headers"], first.kwargs["headers"])  # so it can't be paid twice
        self.assertEqual(payment.gateway_id, "pout_1")

        event = {"payload": {"payout": {"entity": {"id": "pout_1", "status": "processed", "utr": "UTR9"}}}}
        self.assertEqual(self._webhook(event, "wrong"), 403)
        self.assertEqual(payment.state, "processing")
        self.assertEqual(self._webhook(event, "hook"), 200)
        payment.invalidate_recordset()
        self.assertEqual((payment.state, payment.reference), ("paid", "UTR9"))
        self._webhook(event, "hook")
        self.assertEqual(self.env["account.payment"].search_count([("partner_id", "=", self.vendor.id)]), 1)

        event["payload"]["payout"]["entity"].update(status="reversed", status_details={"description": "Account closed"})
        self._webhook(event, "hook")
        payment.invalidate_recordset()
        self.assertEqual((payment.state, payment.error, payment.move_id.amount_residual), ("failed", "Account closed", 1000))

    def test_late_news_about_an_earlier_attempt(self):
        self._razorpayx()
        payment = self._approved()
        first = payment._gateway_reference()
        with patch.object(requests, "request", return_value=Answer(id="pout_1", status="failed")):
            payment.action_pay()
        payment.action_approve()
        with patch.object(requests, "request", side_effect=requests.Timeout) as call:
            payment.action_pay()
        self.assertEqual(call.call_args.kwargs["json"]["reference_id"], payment._gateway_reference())
        self.assertNotEqual(payment._gateway_reference(), first)

        def news(reference, **payout):
            self.assertEqual(self._webhook({"payload": {"payout": {"entity": {"reference_id": reference, **payout}}}}, "hook"), 200)
            payment.invalidate_recordset()
            return payment.state

        self.assertEqual(news(first, id="pout_1", status="failed"), "processing")
        self.assertEqual(news(payment._gateway_reference(), id="pout_2", status="processed", utr="UTR2"), "paid")
        self.assertEqual((payment.gateway_id, payment.reference), ("pout_2", "UTR2"))

    def _webhook(self, event, secret):
        self.env.flush_all()
        body = json.dumps(event).encode()
        signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return self.url_open(f"/api/care/payout/razorpayx/{self.company.id}", data=body, headers={"Content-Type": "application/json", "X-Razorpay-Signature": signature}).status_code

    def test_razorpayx_refuses(self):
        self._razorpayx()
        payment = self._approved()
        key = payment._idempotency_key()
        with patch.object(requests, "request", return_value=Answer(400, error={"description": "Invalid IFSC"})):
            payment.action_pay()
        self.assertEqual((payment.state, payment.error), ("failed", "Invalid IFSC"))
        self.assertNotEqual(payment._idempotency_key(), key)

    def test_supplier_is_told(self):
        self.company.write({"care_payout_gateway": "test", "care_notify_sms": True})
        payment = self._approved()
        payment.action_pay()
        mails = self.env["mail.message"].search([("partner_ids", "in", self.vendor.ids), ("message_type", "=", "user_notification")]).mapped("body")
        for text in ("has been accepted", "We plan to pay", "We have paid"):
            self.assertTrue(any(text in body for body in mails), text)
        texts = self.env["sms.sms"].search([("partner_id", "=", self.vendor.id)]).mapped("body")
        self.assertTrue(any(payment.reference in text for text in texts))
        self.vendor.care_no_notices = True
        count = self.env["mail.message"].search_count([("partner_ids", "in", self.vendor.ids)])
        self._bill("B-9")
        self.assertEqual(self.env["mail.message"].search_count([("partner_ids", "in", self.vendor.ids)]), count)

    def test_bank_file(self):
        self.bank.acc_holder_name = "=MedSupply"
        payment = self._approved()
        action = payment.action_bank_file()
        attachment = self.env["ir.attachment"].browse(int(action["url"].split("/")[3].split("?")[0]))
        self.assertIn("NEFT,1000.00,'=MedSupply,001122334455,HDFC0001234", base64.b64decode(attachment.datas).decode())

    def test_payables_by_age(self):
        bill = self._bill()
        bill.line_ids.filtered(lambda line: line.account_id.account_type == "liability_payable").date_maturity = self.today - timedelta(days=45)
        self.env.flush_all()
        item = self.env["care.open.item"].with_user(self.clerk).search([("move_id", "=", bill.id)])
        self.assertEqual((item.kind, item.age, item.residual), ("payable", "2", 1000))

    def test_resetting_a_bill_cancels_its_plan(self):
        bill = self._bill()
        bill.button_draft()
        self.assertEqual(bill.care_payment_ids.state, "cancelled")
        bill.action_post()
        self.assertEqual(sorted(bill.care_payment_ids.mapped("state")), ["cancelled", "planned"])
