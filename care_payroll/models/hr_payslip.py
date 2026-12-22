from datetime import datetime, time

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrPayslip(models.Model):
    _inherit = "hr.payslip"

    care_gross = fields.Float(string="Gross", compute="_compute_care_totals", store=True)
    care_deductions = fields.Float(string="Deductions", compute="_compute_care_totals", store=True)
    care_net = fields.Float(string="Net Pay", compute="_compute_care_totals", store=True)
    care_emailed_on = fields.Datetime(string="Emailed On", readonly=True, copy=False)

    @api.depends("line_ids.total", "line_ids.code", "line_ids.category_id")
    def _compute_care_totals(self):
        deduction = self.env.ref("care_payroll.category_deduction", raise_if_not_found=False)
        for slip in self:
            slip.care_gross = sum(slip.line_ids.filtered(lambda line: line.code == "GROSS").mapped("total"))
            slip.care_net = sum(slip.line_ids.filtered(lambda line: line.code == "NET").mapped("total"))
            slip.care_deductions = -sum(slip.line_ids.filtered(lambda line: line.category_id == deduction).mapped("total"))

    @api.model
    def get_worked_day_lines(self, contracts, date_from, date_to):
        """
        The days pay is worked out from. HR can correct them on a draft payslip:
        MONTH    working days in the whole period
        WORK100  working days while employed, so joiners and leavers are paid for their part of the month
        LOP      days lost to unpaid leave
        OVERTIME approved extra hours from attendance
        """
        contracts = self._care_contracts(contracts, date_from, date_to)
        lines = super().get_worked_day_lines(contracts, date_from, date_to)
        start, end = datetime.combine(date_from, time.min), datetime.combine(date_to, time.max)
        for contract in contracts.filtered("resource_calendar_id"):
            employee, calendar = contract.employee_id, contract.resource_calendar_id

            def add(code, name, days, hours, sequence, contract=contract):
                lines.append(
                    {
                        "code": code, "name": name, "number_of_days": days, "number_of_hours": hours,
                        "sequence": sequence, "contract_id": contract.id,
                    }
                )

            def scheduled(first, last, employee=employee, calendar=calendar):
                work = employee._get_work_days_data_batch(first, last, calendar=calendar, compute_leaves=False)
                return work[employee.id]

            month = scheduled(start, end)
            add("MONTH", _("Working days in the period"), month["days"], month["hours"], 0)

            # OCA counts from the joining date, but not up to the leaving date or a change of contract
            employed_from = max(start, datetime.combine(contract.date_start, time.min))
            employed_to = min(end, datetime.combine(contract.date_end, time.max)) if contract.date_end else end
            employed = scheduled(employed_from, employed_to) if employed_from <= employed_to else {"days": 0, "hours": 0}
            for line in lines:
                if line["code"] == "WORK100" and line["contract_id"] == contract.id:
                    line.update(number_of_days=employed["days"], number_of_hours=employed["hours"])

            unpaid_hours = sum(
                hours
                for _day, hours, leave in employee.list_leaves(employed_from, employed_to, calendar=calendar)
                if leave[:1].holiday_id.holiday_status_id.unpaid
            )
            if unpaid_hours:
                hours_per_day = month["hours"] / month["days"] if month["days"] else 8
                add("LOP", _("Loss of pay"), unpaid_hours / hours_per_day, unpaid_hours, 90)

            overtime = self.env["hr.attendance.overtime.line"].sudo().search(
                [
                    ("employee_id", "=", employee.id),
                    ("date", ">=", employed_from.date()),
                    ("date", "<=", employed_to.date()),
                    ("status", "=", "approved"),
                ]
            )
            # Attendance also stores missing hours as negative overtime. Those are for HR to handle as leave.
            extra_hours = sum(hours for hours in overtime.mapped("manual_duration") if hours > 0)
            if extra_hours:
                add("OVERTIME", _("Approved overtime"), 0, extra_hours, 95)
        return lines

    @api.model
    def _care_contracts(self, contracts, date_from, date_to):
        """
        Each version of the contracts that applies in the period, for the Indian structure. OCA pays the whole month by
        the latest one, so a raise on the 19th would count from the 1st.
        """
        india = self.env.ref("care_payroll.structure_india", raise_if_not_found=False)
        indian = contracts.filtered(lambda contract: contract.struct_id == india)
        versions = indian.employee_id.version_ids.filtered(
            lambda version: version.contract_date_start
            and version.struct_id == india
            and version.date_start <= date_to
            and (not version.date_end or version.date_end >= date_from)
        )
        return (contracts - indian) | versions.sorted("date_start")

    def _get_employee_contracts(self):
        contracts = super()._get_employee_contracts()
        for slip in self:
            contracts = slip._care_contracts(contracts, slip.date_from, slip.date_to)
        return contracts

    @api.model
    def get_inputs(self, contracts, date_from, date_to):
        """OCA offers no inputs on payslips made from a batch, because there is no payslip yet to take the rules from."""
        contracts = self._care_contracts(contracts, date_from, date_to)
        lines = super().get_inputs(contracts, date_from, date_to)
        if not lines and not self:
            for contract in contracts:
                for payslip_input in contract.struct_id.get_structure_with_parents().get_all_rules().input_ids:
                    lines.append({"name": payslip_input.name, "code": payslip_input.code, "contract_id": contract.id})
        return lines

    def _care_share(self, contract):
        """This contract's part of the days on the payslip."""
        lines = self.worked_days_line_ids.filtered(lambda line: line.code == "WORK100")
        worked_all = sum(lines.mapped("number_of_days"))
        return sum(lines.filtered(lambda line: line.contract_id == contract).mapped("number_of_days")) / worked_all if worked_all else 1

    def _care_pf_wages(self, ceiling):
        """The wages PF was taken from. Like the salary rule, each contract gets its part of the ceiling."""
        self.ensure_one()
        wages = 0
        for contract in self.line_ids.filtered(lambda line: line.code == "PF").contract_id:
            basic = sum(self.line_ids.filtered(lambda line: line.code == "BASIC" and line.contract_id == contract).mapped("total"))
            wages += min(basic, ceiling * self._care_share(contract))
        return round(wages)

    def get_current_contract_dict(self, contract, contracts):
        """
        What the Indian salary rules read as `current_contract`. A raise in the middle of the month gives a payslip
        two contracts, and the rules run once for each:
        paid_ratio      the part of the month's wage earned under this contract
        share           this contract's part of the days on the payslip, to split monthly amounts and ceilings
        hourly_wage, overtime_hours, inputs
        """
        res = super().get_current_contract_dict(contract, contracts)

        def total(code, field="number_of_days", lines=self.worked_days_line_ids.filtered(lambda line: line.contract_id == contract)):
            return sum(lines.filtered(lambda line: line.code == code).mapped(field))

        month, worked = total("MONTH"), total("WORK100")
        month_hours = total("MONTH", "number_of_hours")
        inputs = self.input_line_ids.filtered(lambda line: line.contract_id == contract)
        return {
            **res,
            "paid_ratio": max(0, min(1, (worked - total("LOP")) / month)) if month else 0,
            "share": self._care_share(contract),
            "hourly_wage": contract.wage / month_hours if month_hours else 0,
            "overtime_hours": total("OVERTIME", "number_of_hours"),
            "bonus": sum(inputs.filtered(lambda line: line.code == "BONUS").mapped("amount")),
            "other_deduction": sum(inputs.filtered(lambda line: line.code == "OTHER_DED").mapped("amount")),
        }

    def localdict_hook(self, localdict):
        """Start each contract's category totals from zero. OCA carries them over, which pays the first part twice."""
        localdict = super().localdict_hook(localdict)
        if localdict["contract"].struct_id == self.env.ref("care_payroll.structure_india", raise_if_not_found=False):
            localdict["categories"].dict.clear()
        return localdict

    def _care_pdf(self):
        """The payslip as a PDF, without needing payroll rights. Check who is asking before calling it."""
        self.ensure_one()
        content, _type = self.env["ir.actions.report"].sudo()._render_qweb_pdf("payroll.action_report_payslip", self.ids)
        return content

    def action_care_email(self):
        template = self.env.ref("care_payroll.mail_template_payslip")
        not_done = self.filtered(lambda slip: slip.state != "done")
        if not_done:
            raise UserError(_("Confirm the payslips before emailing them: %s", ", ".join(not_done.mapped("employee_id.name"))))
        no_email = self.employee_id.filtered(lambda employee: not (employee.private_email or employee.work_email))
        if no_email:
            raise UserError(_("These employees have no email address: %s", ", ".join(no_email.mapped("name"))))
        for slip in self:
            template.send_mail(slip.id, email_values={"attachment_ids": [(0, 0, {
                "name": f"Payslip {slip.date_from:%B %Y}.pdf",
                "raw": slip._care_pdf(),
                "mimetype": "application/pdf",
            })]})
            slip.care_emailed_on = fields.Datetime.now()

    def action_care_download(self):
        self.ensure_one()
        return {"type": "ir.actions.act_url", "url": f"/care/payslip/{self.id}.pdf", "target": "new"}


class HrPayrollStructure(models.Model):
    _inherit = "hr.payroll.structure"

    # Empty means every company, so facilities kept as separate companies can share the Indian structure
    company_id = fields.Many2one(required=False)


class HrPayslipLine(models.Model):
    _inherit = "hr.payslip.line"

    # Stored so the salary register can be grouped by them
    care_date_from = fields.Date(string="Period", related="slip_id.date_from", store=True)
    care_department_id = fields.Many2one(related="slip_id.contract_id.department_id", string="Department", store=True)
    care_state = fields.Selection(related="slip_id.state", string="Payslip Status", store=True)
