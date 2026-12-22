import functools
import json
from datetime import date
from typing import Optional

from pydantic import BaseModel, ValidationError

from odoo import http
from odoo.exceptions import AccessError, UserError
from odoo.http import request

from odoo.addons.care_connector.authentication.authenticate_user import UserAuthentication


class DepartmentData(BaseModel):
    x_care_id: str
    name: str
    parent: Optional["DepartmentData"] = None


class EmployeeData(BaseModel):
    x_care_id: str
    name: str
    email: str | None = None
    phone: str | None = None
    gender: str | None = None
    birthday: date | None = None
    job_title: str | None = None
    departments: list[DepartmentData] = []
    roles: list[str] = []
    retired: bool = False
    # Sent when all users are synced at once: they already work here, so nothing for new staff should start
    existing: bool = False


def care_api(handler):
    """Sign Care in, and answer errors the way the other Care endpoints do. A failed call keeps nothing."""

    @functools.wraps(handler)
    def wrapper(self, *args, **kwargs):
        try:
            env = UserAuthentication.get_authenticated_user(request.httprequest.headers.get("Authorization"))
        except ValueError as error:
            return request.make_json_response({"success": False, "message": str(error)}, status=401)
        try:
            if not env.user.has_group("hr.group_hr_user"):
                raise AccessError("")
            with env.cr.savepoint():
                result = handler(self, env, *args, **kwargs)
            return result if isinstance(result, http.Response) else request.make_json_response({"success": True, **result})
        except LookupError as error:
            return request.make_json_response({"success": False, "message": str(error.args[0])}, status=404)
        except AccessError:
            message = "The Odoo user Care signs in with isn't allowed to do this"
            return request.make_json_response({"success": False, "message": message}, status=403)
        except (ValidationError, UserError, ValueError) as error:
            return request.make_json_response({"success": False, "message": str(error)}, status=400)

    return wrapper


def find_employee(env, x_care_id):
    employee = env["hr.employee"].search([("x_care_id", "=", x_care_id)], limit=1) if x_care_id else None
    if not employee:
        raise LookupError("This Care user has no employee record in Odoo")
    return employee


class CareEmployeeController(http.Controller):
    @http.route("/api/care/hr/employee", type="http", auth="public", methods=["POST"], csrf=False)
    @care_api
    def upsert(self, env, **kwargs):
        data = EmployeeData(**json.loads(request.httprequest.data))
        employee = env["hr.employee"].sudo()._care_upsert(data)  # may touch the contact and user, which HR can't
        return {"employee": {"id": employee.id, "staff_number": employee.staff_number} if employee else None}

    @http.route("/api/care/hr/self-service", type="http", auth="public", methods=["GET"], csrf=False)
    @care_api
    def self_service(self, env, x_care_id=None, **kwargs):
        return {"employee": find_employee(env, x_care_id)._care_self_service()}
