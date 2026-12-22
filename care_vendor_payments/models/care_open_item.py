from odoo import fields, models


class CareOpenItem(models.Model):
    """Community has no aged payable or receivable report. This is one line per bill or invoice that isn't settled."""

    _name = "care.open.item"
    _description = "Payables and Receivables"
    _auto = False
    _order = "due_on"

    kind = fields.Selection([("payable", "Owed to Suppliers"), ("receivable", "Owed by Customers")], readonly=True)
    partner_id = fields.Many2one("res.partner", readonly=True)
    move_id = fields.Many2one("account.move", string="Document", readonly=True)
    date = fields.Date(readonly=True)
    due_on = fields.Date(string="Due On", readonly=True)
    days_late = fields.Integer(readonly=True, aggregator="max")
    age = fields.Selection([("0", "Not due"), ("1", "1 to 30 days"), ("2", "31 to 60 days"), ("3", "61 to 90 days"), ("4", "Over 90 days")], string="Late By", readonly=True)
    amount = fields.Monetary(string="Original Amount", readonly=True)
    residual = fields.Monetary(string="Still Owed", readonly=True)
    company_id = fields.Many2one("res.company", readonly=True)
    currency_id = fields.Many2one("res.currency", readonly=True)

    @property
    def _table_query(self):
        return """
            SELECT item.*,
                   CASE WHEN days_late <= 0 THEN '0' WHEN days_late <= 30 THEN '1' WHEN days_late <= 60 THEN '2' WHEN days_late <= 90 THEN '3' ELSE '4' END AS age
              FROM (
                SELECT line.id, CASE WHEN account.account_type = 'liability_payable' THEN 'payable' ELSE 'receivable' END AS kind,
                       line.partner_id, line.move_id, line.date, COALESCE(line.date_maturity, line.date) AS due_on,
                       CURRENT_DATE - COALESCE(line.date_maturity, line.date) AS days_late,
                       CASE WHEN account.account_type = 'liability_payable' THEN -line.balance ELSE line.balance END AS amount,
                       CASE WHEN account.account_type = 'liability_payable' THEN -line.amount_residual ELSE line.amount_residual END AS residual,
                       line.company_id, company.currency_id
                  FROM account_move_line line
                  JOIN account_account account ON account.id = line.account_id
                  JOIN res_company company ON company.id = line.company_id
                 WHERE account.account_type IN ('liability_payable', 'asset_receivable')
                   AND line.parent_state = 'posted' AND line.amount_residual != 0
              ) item
        """
