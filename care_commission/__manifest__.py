{
    "name": "Care: Commission for Odoo Community",
    "summary": "Pay doctors and other staff a commission per invoice line, without Odoo Enterprise",
    "description": """
        Enterprise's sale_commission isn't part of Odoo Community. This add-on covers what Care needs from it:
        - The person who earns the commission is set on each invoice line (Care sends the requesting doctor)
        - Commission plans with rates per product or product category, for a period and chosen people
        - A report of commission earned, by person, product and month
    """,
    "version": "19.0.1.0.0",
    "category": "Accounting",
    "author": "Open Healthcare Network",
    "license": "LGPL-3",
    "depends": ["care_connector"],
    # The Enterprise version of the same feature. Both add commission_user_id to invoice lines.
    "excludes": ["sale_commission_line_level"],
    "data": [
        "security/ir.model.access.csv",
        "security/commission_security.xml",
        "views/commission_views.xml",
        "views/account_move_views.xml",
    ],
    "installable": True,
}
