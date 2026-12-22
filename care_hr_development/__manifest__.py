{
    "name": "Care: Appraisals and Training",
    "summary": "Performance ratings, a training calendar, attendance, tests and feedback",
    "description": """
* Appraisals with weighted criteria per job: the person rates themselves, their manager rates them, both see the result
* Training needs found in an appraisal carry over to the training calendar
* Courses for a job or department, with trainer, mode, topics, prerequisites and how long they stay valid
* Sessions invite the staff who need them, remind them, and record who came
* A test and a feedback form after each session, and a report by course, department and period
""",
    "version": "19.0.1.0.0",
    "category": "Human Resources",
    "author": "Open Healthcare Network",
    "license": "LGPL-3",
    "depends": ["care_hr", "hr_skills", "event", "survey"],
    "data": [
        "security/development_security.xml",
        "security/ir.model.access.csv",
        "data/development_data.xml",
        "views/care_appraisal_views.xml",
        "views/care_training_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
}
