{
    "name": "Care: India Payroll for Odoo Community",
    "summary": "Monthly payroll with PF, ESI, professional tax and TDS on the open source OCA payroll",
    "description": """
Covers what Enterprise's hr_payroll and l10n_in_hr_payroll did for Care, on top of OCA's payroll add-ons.

* An Indian salary structure with PF, ESI, professional tax, TDS, overtime and employer contributions
* Pay follows unpaid leave, joining and leaving dates, and approved overtime from attendance
* Batches that compute, confirm and email payslips, a salary register, and the PF return (ECR) file
* Staff can see and download their own payslips, in Odoo and through Care

Ceilings and rates are company settings. Check them against the current rules before each financial year.
""",
    "version": "19.0.1.0.0",
    "category": "Human Resources/Payroll",
    "author": "Open Healthcare Network",
    "license": "LGPL-3",
    # payroll and payroll_account come from https://github.com/OCA/payroll
    "depends": ["care_hr", "payroll", "payroll_account", "hr_attendance", "hr_holidays"],
    "data": [
        "security/ir.model.access.csv",
        "security/payroll_security.xml",
        "data/salary_rules.xml",
        "data/mail_template.xml",
        "views/hr_employee_views.xml",
        "views/hr_payslip_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
}
