import base64
from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import UserError


class HrPayslipRun(models.Model):
    _inherit = "hr.payslip.run"

    care_net_total = fields.Float(string="Net Pay", compute="_compute_care_net_total")
    care_ecr_file = fields.Binary(string="PF Return File", readonly=True, copy=False, attachment=True)
    care_ecr_name = fields.Char(readonly=True, copy=False)

    def _compute_care_net_total(self):
        for run in self:
            run.care_net_total = sum(run.slip_ids.filtered(lambda slip: slip.state != "cancel").mapped("care_net"))

    def action_care_compute(self):
        """Recompute the payslips that aren't confirmed, with the days and inputs they have now."""
        slips = self.slip_ids.filtered(lambda slip: slip.state in ("draft", "verify"))
        slips.compute_sheet()

    def action_care_confirm(self):
        # One at a time: OCA's confirm step reads a setting that only works on a single payslip
        for slip in self.slip_ids.filtered(lambda slip: slip.state == "verify"):
            slip.action_payslip_done()

    def action_care_email(self):
        slips = self.slip_ids.filtered(lambda slip: slip.state == "done" and not slip.care_emailed_on)
        if not slips:
            raise UserError(_("There are no confirmed payslips left to email."))
        slips.action_care_email()

    def action_care_ecr(self):
        """
        EPFO's ECR text file: one line per member, fields split by #~#.
        UAN, name, gross, EPF wages, EPS wages, EDLI wages, EPF share, EPS share, difference, unpaid days, refunds
        """
        self.ensure_one()
        company, rows, missing = self.company_id, [], []
        for slip in self.slip_ids.filtered(lambda slip: slip.state == "done").sorted(lambda slip: slip.employee_id.name):
            total = defaultdict(float)
            for line in slip.line_ids:
                total[line.code] += line.total
            share = round(-total["PF"])
            if not share:
                continue
            employee = slip.employee_id.sudo()
            if not employee.care_uan:
                missing.append(employee.name)
                continue
            epf_wages = round(min(total["BASIC"], company.care_pf_ceiling))
            eps_wages = round(min(total["BASIC"], company.care_eps_ceiling))
            eps_share = round(eps_wages * company.care_eps_rate / 100)
            unpaid_days = round(sum(slip.worked_days_line_ids.filtered(lambda line: line.code == "LOP").mapped("number_of_days")))
            rows.append(
                [
                    employee.care_uan, employee.name.upper(), round(total["GROSS"]), epf_wages, eps_wages, epf_wages,
                    share, eps_share, share - eps_share, unpaid_days, 0,
                ]
            )
        if missing:
            raise UserError(_("Add the UAN of these employees first: %s", ", ".join(missing)))
        if not rows:
            raise UserError(_("No confirmed payslip in this batch has a PF deduction."))
        content = "\n".join("#~#".join(map(str, row)) for row in rows)
        self.write(
            {
                "care_ecr_file": base64.b64encode(content.encode()),
                "care_ecr_name": f"ECR-{self.date_start:%Y-%m}.txt",
            }
        )
