from odoo import http
from odoo.http import content_disposition, request

from odoo.addons.care_hr.controllers.employee import care_api, find_employee


def pdf_response(slip):
    headers = [
        ("Content-Type", "application/pdf"),
        ("Content-Disposition", content_disposition(f"Payslip {slip.date_from:%Y-%m}.pdf")),
        ("Cache-Control", "no-store"),
    ]
    return request.make_response(slip._care_pdf(), headers)


class CarePayslipController(http.Controller):
    @http.route("/care/payslip/<int:slip_id>.pdf", type="http", auth="user")
    def my_payslip(self, slip_id):
        """Someone's own payslip, for staff without payroll rights."""
        slip = request.env["hr.payslip"].sudo().search(
            [("id", "=", slip_id), ("state", "=", "done"), ("employee_id.user_id", "=", request.env.uid)]
        )
        if not slip:
            raise request.not_found()
        return pdf_response(slip)

    @http.route("/api/care/hr/payslip/<int:slip_id>", type="http", auth="public", methods=["GET"], csrf=False)
    @care_api
    def care_payslip(self, env, slip_id, x_care_id=None, **kwargs):
        employee = find_employee(env, x_care_id)
        slip = env["hr.payslip"].sudo().search([("id", "=", slip_id), ("state", "=", "done"), ("employee_id", "=", employee.id)])
        if not slip:
            raise LookupError("Payslip not found")
        return pdf_response(slip)
