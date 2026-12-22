from . import controllers, models


def post_init_hook(env):
    for company in env["res.company"].search([("chart_template", "!=", False)]):
        company._care_payroll_set_accounts()
