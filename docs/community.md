# Running Care on Odoo 19 Community

These add-ons run on Odoo 19 Community, without an Enterprise subscription. What came from Enterprise is replaced by
the add-ons below and by [OCA payroll](https://github.com/OCA/payroll) (LGPL-3).

## Start an instance

```bash
export CARE_ODOO_PASSWORD=...     # what Care signs in with
export ODOO_ADMIN_PASSWORD=...    # the Odoo admin
docker compose up -d --build
```

`odoo-setup` creates the database for an Indian company, installs every add-on, sets the
passwords, adds the journals and payment methods Care pays into (cash, bank, card, debit card and Care of Account), and
stops. Odoo then
starts on port 8069. The same command updates an existing instance. Data is kept in the volumes `odoo-db` and
`odoo-data`; `docker compose down -v` deletes them.

Optional: `ODOO_PORT`, `ODOO_DB` (default `odoo`), `CARE_ODOO_USERNAME` (default `care-integration`),
`ODOO_DB_PASSWORD`, and `ODOO_MODULES`, a comma-separated list that replaces the full one. Put HTTPS in front of it
before real use.

Then configure [care_odoo_be](https://github.com/ohcnetwork/care_odoo_be) in Care:

```bash
CARE_ODOO_HOST=localhost
CARE_ODOO_PORT=8069
CARE_ODOO_PROTOCOL=http
CARE_ODOO_DATABASE=odoo
CARE_ODOO_USERNAME=care-integration
CARE_ODOO_PASSWORD=...
CARE_ODOO_HR_SYNC=true
```

and send what Care already has, in this order:

```bash
python manage.py sync_to_odoo all
```

The last step needs the Celery worker only for later changes; it sends everything itself, at about one record a second.
Payments sync only when they name a billing counter (location), and cash only while that cashier has an open cash session.
So load Care's own test fixtures before you switch the plugin on.

Don't reuse a Care username for the Odoo admin or integration user: Care finds Odoo users by username.

## Add-ons

| Area | Add-on | On Community |
| --- | --- | --- |
| Finance | `care_connector`, `account_discounts`, `care_custom_reports`, `care_insurance`, `care_partner_ssmmid`, `care_register_reports`, `cash_denomination`, `cash_voucher`, `grn_number_in_vendor_bill`, `partner_drug_license`, `payment_voucher`, `sales_journal_tax_selection`, `tds_rounding` | Same as on Enterprise |
| Doctor commission | `care_commission` | Replaces `sale_commission_line_level` and `sale_partner_salesperson` |
| Supplier bills | `care_vendor_payments` | New: bill rules, approval, scheduled payments, supplier notices, dues by age |
| Staff | `care_hr` | New: employees and departments from Care, staff file with expiry reminders |
| Payroll | `care_payroll` | Replaces the Enterprise payroll. Uses OCA `payroll` and `payroll_account` |
| Duty roster | `care_hr_roster` | Replaces Enterprise Planning |
| Hiring to exit | `care_hr_lifecycle` | New: requisitions, recruitment, induction and exit checklists |
| Appraisal and training | `care_hr_development` | Replaces Enterprise Appraisals |

Not for Community, as they change Enterprise add-ons: `hr_payroll_account_partner_fix`, `l10n_in_hr_payroll_fix`,
`sale_commission_line_level`, `sale_partner_salesperson`, `trial_balance_debit_credit`.

Don't install the Community replacements next to the Enterprise add-ons they replace.

## Set up after installing

1. **Vendor bills**: choose a GRN sequence on each bill before posting, or map store locations to sequences with
   `CARE_ODOO_GRN_SEQUENCE_MAP` in Care. The bill rules only warn at first, except for duplicates. Set them to block when
   you are ready.
2. **Payroll**: Settings > Payroll holds the PF, ESI, professional tax and TDS settings. The defaults follow the rules
   known in December 2026, such as the PF wage ceiling of ₹25,000. **Have your accountant confirm every rate before the
   first payroll.**
3. **Supplier payments**: Settings > Invoicing > Supplier Payments chooses how suppliers are paid. Paying by hand, or with a
   file for the bank, needs no account. RazorpayX needs its keys, the account number and a webhook to
   `https://<odoo>/api/care/payout/razorpayx/<company id>`. The `test` gateway pays nobody and is meant for trials.
   Try RazorpayX in its test mode first: the add-on is tested against simulated answers only.
4. **Roster**: add shift types, duty rules and staffing needs, then generate a roster.
5. **Email and SMS**: payslips, rosters and notices need an outgoing mail server. SMS uses Odoo's own SMS service.
6. **Staff access**: open an employee and choose *Give Odoo Access* for staff who should see their own shifts, leave,
   payslips and appraisal in Odoo. Community has no fee per user.

## Tests

```bash
docker compose run --rm --no-deps -v "$PWD:/mnt/extra-addons:ro" odoo-setup \
  odoo -d test -i care_vendor_payments --test-tags /care_vendor_payments --stop-after-init
```
