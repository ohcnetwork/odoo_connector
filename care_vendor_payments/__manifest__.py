{
    "name": "Care: Supplier Bills and Payments",
    "summary": "Bill checks, scheduled supplier payments over NEFT, RTGS, IMPS or UPI, and notices to suppliers",
    "description": """
* Rules that check a supplier's bill before it's posted, also against the purchase order in Care
* A payment schedule per supplier: on the due date, some days after the bill, each week or each month
* Approval before money leaves, then payment through the bank by hand, a bank file, or RazorpayX
* Emails and text messages to suppliers when a bill is accepted, a payment is planned, made or delayed
* What is owed to suppliers and by customers, by how late it is
""",
    "version": "19.0.1.0.0",
    "category": "Accounting/Accounting",
    "author": "Open Healthcare Network",
    "license": "LGPL-3",
    "depends": ["care_connector", "account", "sms"],
    "data": [
        "security/ir.model.access.csv",
        "security/vendor_security.xml",
        "data/vendor_data.xml",
        "views/care_bill_rule_views.xml",
        "views/care_vendor_payment_views.xml",
        "views/care_open_item_views.xml",
        "views/inherited_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "installable": True,
}
