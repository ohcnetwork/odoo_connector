import json
from datetime import date

from pydantic import BaseModel, NonNegativeInt

from odoo import http
from odoo.http import request

from odoo.addons.care_hr.controllers.employee import care_api


class WorkloadData(BaseModel):
    department: str
    date: date
    patients: NonNegativeInt


class WorkloadBatch(BaseModel):
    workload: list[WorkloadData]


class CareWorkloadController(http.Controller):
    @http.route("/api/care/hr/workload", type="http", auth="public", methods=["POST"], csrf=False)
    @care_api
    def workload(self, env, **kwargs):
        """Patients per department and day. Departments Odoo doesn't know yet are skipped."""
        rows = WorkloadBatch(**json.loads(request.httprequest.data)).workload
        departments = env["hr.department"].search([("x_care_id", "in", [row.department for row in rows])])
        by_care_id = {department.x_care_id: department for department in departments}
        saved, Workload = 0, env["care.workload"].sudo()
        for row in rows:
            if department := by_care_id.get(row.department):
                vals = {"department_id": department.id, "date": row.date}
                record = Workload.search([(field, "=", value) for field, value in vals.items()])
                if record:
                    record.patients = row.patients
                else:
                    Workload.create({**vals, "patients": row.patients})
                saved += 1
        return {"saved": saved, "skipped": len(rows) - saved}
