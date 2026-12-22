from odoo import fields, models

# (company setting, label, account type, code) of the accounts salaries post to
ACCOUNTS = [
    ("salary", "Salaries and Wages", "expense", "CARESAL1"),
    ("employer", "Employer PF and ESI Contributions", "expense", "CARESAL2"),
    ("net", "Salaries Payable", "liability_current", "CARESAL3"),
    ("pf", "Provident Fund Payable", "liability_current", "CARESAL4"),
    ("esi", "ESI Payable", "liability_current", "CARESAL5"),
    ("pt", "Professional Tax Payable", "liability_current", "CARESAL6"),
    ("tds", "TDS on Salaries Payable", "liability_current", "CARESAL7"),
    ("other", "Other Salary Recoveries", "liability_current", "CARESAL8"),
]
# Salary rule: (debit, credit). A deduction is a negative amount, so debiting its account credits it.
RULE_ACCOUNTS = {
    "rule_gross": ("salary", None),
    "rule_pf": ("pf", None),
    "rule_esi": ("esi", None),
    "rule_pt": ("pt", None),
    "rule_tds": ("tds", None),
    "rule_other_deduction": ("other", None),
    "rule_net": (None, "net"),
    "rule_pf_employer": ("employer", "pf"),
    "rule_esi_employer": ("employer", "esi"),
}


class ResCompany(models.Model):
    _inherit = "res.company"

    # Rs 25,000 since 17 September 2026
    care_pf_ceiling = fields.Monetary(string="PF Wage Ceiling", default=25000)
    care_pf_rate = fields.Float(string="PF Rate (%)", default=12, help="Paid by the employee, and again by the employer.")
    # Kept apart from the PF ceiling: raising one doesn't by itself raise the other
    care_eps_ceiling = fields.Monetary(
        string="Pension (EPS) Wage Ceiling",
        default=15000,
        help="Decides how the employer's PF share is split between pension and provident fund in the PF return.",
    )
    care_eps_rate = fields.Float(string="Pension (EPS) Rate (%)", default=8.33, digits=(16, 4))
    care_esi_ceiling = fields.Monetary(string="ESI Wage Ceiling", default=21000)
    care_esi_rate = fields.Float(string="ESI Employee Rate (%)", default=0.75, digits=(16, 4))
    care_esi_employer_rate = fields.Float(string="ESI Employer Rate (%)", default=3.25, digits=(16, 4))
    care_overtime_factor = fields.Float(string="Overtime Pay Factor", default=2, help="Times the normal hourly wage.")

    def _care_payroll_set_accounts(self):
        """Give the salary rules accounts to post to, without touching any that were already chosen."""
        self.ensure_one()
        Account = self.env["account.account"].with_company(self)
        accounts = {}
        for key, name, account_type, code in ACCOUNTS:
            accounts[key] = Account.search([("code", "=", code), ("company_ids", "in", self.id)], limit=1) or Account.create(
                {"name": name, "code": code, "account_type": account_type, "company_ids": [(6, 0, self.ids)]}
            )
        for rule_name, (debit, credit) in RULE_ACCOUNTS.items():
            rule = self.env.ref(f"care_payroll.{rule_name}").with_company(self)
            if not rule.account_debit and not rule.account_credit:
                rule.write(
                    {
                        "account_debit": debit and accounts[debit].id,
                        "account_credit": credit and accounts[credit].id,
                    }
                )


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    care_payroll_currency_id = fields.Many2one(related="company_id.currency_id")
    care_pf_ceiling = fields.Monetary(related="company_id.care_pf_ceiling", readonly=False, currency_field="care_payroll_currency_id")
    care_pf_rate = fields.Float(related="company_id.care_pf_rate", readonly=False)
    care_eps_ceiling = fields.Monetary(related="company_id.care_eps_ceiling", readonly=False, currency_field="care_payroll_currency_id")
    care_eps_rate = fields.Float(related="company_id.care_eps_rate", readonly=False)
    care_esi_ceiling = fields.Monetary(related="company_id.care_esi_ceiling", readonly=False, currency_field="care_payroll_currency_id")
    care_esi_rate = fields.Float(related="company_id.care_esi_rate", readonly=False)
    care_esi_employer_rate = fields.Float(related="company_id.care_esi_employer_rate", readonly=False)
    care_overtime_factor = fields.Float(related="company_id.care_overtime_factor", readonly=False)
