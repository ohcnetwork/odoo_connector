{
    "name": "Care: Duty Roster",
    "summary": "Shifts, duty rules, automatic rosters, swaps, notices and staffing forecasts",
    "description": """
A duty roster for Odoo Community, where Enterprise's Planning app isn't available.

* Shift types, and duty rules on rest, weekly hours, days in a row and night duty
* Staff needed per department and shift, as a fixed number or from the expected patients
* Automatic rosters that follow the rules, approved leave, skills and what staff prefer
* Shift swaps and changes, agreed by the colleague and approved by the roster manager
* Publishing tells staff about their shifts, and announcements reach whole departments
* The planned roster against attendance, and the staff needed in the coming weeks from past workload
""",
    "version": "19.0.1.0.0",
    "category": "Human Resources",
    "author": "Open Healthcare Network",
    "license": "LGPL-3",
    "depends": ["care_hr", "hr_attendance", "hr_holidays", "hr_skills"],
    "data": [
        "security/roster_security.xml",
        "security/ir.model.access.csv",
        "data/roster_data.xml",
        "report/roster_report.xml",
        "views/care_shift_views.xml",
        "views/care_shift_swap_views.xml",
        "views/care_staffing_views.xml",
        "views/roster_setup_views.xml",
        "views/menus.xml",
    ],
    "application": True,
    "installable": True,
}
