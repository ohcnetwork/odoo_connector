import calendar
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .care_vendor_payment import MODES


class ResPartner(models.Model):
    _inherit = "res.partner"

    care_payment_mode = fields.Selection(MODES, string="Pay By", groups="account.group_account_invoice,account.group_account_readonly")
    care_upi_id = fields.Char(string="UPI ID", groups="account.group_account_invoice,account.group_account_readonly")
    care_schedule = fields.Selection(
        [("due", "On the due date"), ("days", "Days after the bill"), ("weekly", "Each week"), ("monthly", "Each month")],
        string="Payment Schedule", default="due", groups="account.group_account_invoice,account.group_account_readonly",
    )
    care_schedule_days = fields.Integer(string="Days After the Bill", default=30, groups="account.group_account_invoice,account.group_account_readonly")
    care_schedule_weekday = fields.Selection(
        [("0", "Monday"), ("1", "Tuesday"), ("2", "Wednesday"), ("3", "Thursday"), ("4", "Friday"), ("5", "Saturday"), ("6", "Sunday")],
        string="Weekday", default="4", groups="account.group_account_invoice,account.group_account_readonly",
    )
    care_schedule_day = fields.Integer(string="Day of the Month", default=10, groups="account.group_account_invoice,account.group_account_readonly")
    care_no_notices = fields.Boolean(string="Don't Send Payment Notices")

    @api.constrains("care_schedule_day", "care_schedule_days")
    def _check_care_schedule(self):
        for partner in self:
            if not 1 <= partner.care_schedule_day <= 31 or partner.care_schedule_days < 0:
                raise ValidationError(self.env._("Choose a day of the month from 1 to 31, and zero or more days."))

    def _care_payment_date(self, move):
        """When this supplier's bill gets paid: the first payment day from the due date on, and never in the past."""
        partner, today = self.sudo().commercial_partner_id, fields.Date.context_today(self)
        date = move.invoice_date_due or move.invoice_date or today
        if partner.care_schedule == "days":
            date = (move.invoice_date or today) + timedelta(days=partner.care_schedule_days)
        date = max(date, today)
        if partner.care_schedule == "weekly":
            date += timedelta(days=(int(partner.care_schedule_weekday) - date.weekday()) % 7)
        elif partner.care_schedule == "monthly":
            for month in (date.replace(day=1), date.replace(day=1) + relativedelta(months=1)):
                last = calendar.monthrange(month.year, month.month)[1]
                payday = month.replace(day=min(partner.care_schedule_day, last))
                if payday >= date:
                    return payday
        return date

    def _care_supplier_notice(self, record, event):
        """Tell the supplier what happened to their bill. It's kept in the record's log."""
        partner, company = self.sudo().commercial_partner_id, record.company_id.sudo()
        if partner.care_no_notices:
            return
        # Only what was agreed with the supplier goes out: not our reasons, and not the bank's error
        move = record if record._name == "account.move" else record.move_id
        bill, amount = move.ref or move.name, record.currency_id.format(record.amount_total if move == record else record.amount)
        _ = self.with_context(lang=partner.lang).env._
        if event == "accepted":
            text = _("Your bill %(bill)s for %(amount)s has been accepted.", bill=bill, amount=amount)
        elif event == "planned":
            text = _("We plan to pay %(amount)s for your bill %(bill)s on %(date)s.", amount=amount, bill=bill, date=f"{record.date:%d %b %Y}")
        elif event == "paid":
            text = _("We have paid %(amount)s for your bill %(bill)s. Reference: %(reference)s.", amount=amount, bill=bill, reference=record.reference or record.name)
        else:
            text = _("Our payment of %(amount)s for your bill %(bill)s is delayed. We are looking into it.", amount=amount, bill=bill)
        record = record.sudo()
        if company.care_notify_email and partner.email:
            body = Markup("<p>%s</p><p>%s</p><p>%s</p>") % (_("Dear %s,", partner.name), text, company.name)
            record.message_notify(subject=_("Your bill %s", bill), body=body, partner_ids=partner.ids, email_from=company.email_formatted, email_layout_xmlid="mail.mail_notification_light")
            record.message_post(body=self.env._("Emailed to the supplier: %s", text), subtype_xmlid="mail.mt_note")
        if company.care_notify_sms and partner.phone:
            record._message_sms(f"{text} {company.name}", partner_ids=partner.ids)


class ResPartnerBank(models.Model):
    _inherit = "res.partner.bank"

    care_ifsc = fields.Char(string="IFSC")

    def _care_ifsc(self):
        return (self.care_ifsc or self.bank_bic or "").strip().upper()

    @api.constrains("care_ifsc")
    def _check_care_ifsc(self):
        for bank in self.filtered("care_ifsc"):
            code = bank._care_ifsc()
            if not (len(code) == 11 and code[:4].isalpha() and code[4] == "0" and code[5:].isalnum()):
                raise ValidationError(self.env._("%s isn't a valid IFSC.", bank.care_ifsc))
