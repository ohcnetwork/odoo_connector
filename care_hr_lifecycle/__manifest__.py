{
    "name": "Care: Recruitment, Induction and Exit",
    "summary": "Rules and checklists for hiring, inducting and releasing staff",
    "description": """
* Requisitions that need approval before a position opens
* Checklists for recruitment, induction and exit, chosen by job and department
* Each step has someone responsible and a due date, and can need a document or a filled in form
* Nobody is hired or released until the mandatory steps are done
* Induction feedback from new staff, and exit trends by reason and department
""",
    "version": "19.0.1.0.0",
    "category": "Human Resources",
    "author": "Open Healthcare Network",
    "license": "LGPL-3",
    "depends": ["care_hr", "hr_recruitment", "survey"],
    "data": [
        "security/ir.model.access.csv",
        "security/lifecycle_security.xml",
        "data/lifecycle_data.xml",
        "data/checklist_templates.xml",
        "views/care_checklist_views.xml",
        "views/care_job_requisition_views.xml",
        "views/hr_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
}
