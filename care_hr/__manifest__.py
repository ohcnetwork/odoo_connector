{
    "name": "Care: Staff",
    "summary": "Keep Odoo employees and departments in line with Care users",
    "description": """
        - Creates an employee for each Care user, with department, role, contact details and date of birth
        - Gives every employee a unique staff number, which can't be edited
        - Lets Care read what a staff member may see about themselves (other Care HR add-ons add to it)
    """,
    "version": "19.0.1.0.0",
    "category": "Human Resources",
    "author": "Open Healthcare Network",
    "license": "LGPL-3",
    "depends": ["care_connector", "hr"],
    "data": [
        "data/ir_sequence_data.xml",
        "views/hr_employee_views.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
}
