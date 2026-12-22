from odoo import fields, models, tools


class CareCommissionReport(models.Model):
    _name = "care.commission.report"
    _description = "Commission Earned"
    _auto = False
    _order = "date desc, id desc"

    date = fields.Date(readonly=True)
    user_id = fields.Many2one("res.users", string="Person", readonly=True)
    move_id = fields.Many2one("account.move", string="Invoice", readonly=True)
    partner_id = fields.Many2one("res.partner", string="Customer", readonly=True)
    product_id = fields.Many2one("product.product", readonly=True)
    plan_id = fields.Many2one("care.commission.plan", string="Plan", readonly=True)
    company_id = fields.Many2one("res.company", readonly=True)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id")
    line_amount = fields.Monetary(readonly=True, help="Invoice line without tax. Credit notes count as negative.")
    rate = fields.Float(string="Rate (%)", readonly=True, aggregator=None)
    commission = fields.Monetary(readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        # One plan pays each line: the latest one that covers its date and person, and within it
        # the most specific rate (product, then the closest category, then a rate for everything).
        self.env.cr.execute(
            f"""
            CREATE VIEW {self._table} AS
            SELECT line.id,
                   move.invoice_date AS date,
                   COALESCE(line.commission_user_id, move.invoice_user_id) AS user_id,
                   move.id AS move_id,
                   move.partner_id,
                   line.product_id,
                   paid.plan_id,
                   line.company_id,
                   -line.balance AS line_amount,
                   paid.rate,
                   ROUND(-line.balance * paid.rate::numeric / 100, 2) AS commission
              FROM account_move_line line
              JOIN account_move move ON move.id = line.move_id
         LEFT JOIN product_product product ON product.id = line.product_id
         LEFT JOIN product_template template ON template.id = product.product_tmpl_id
         LEFT JOIN product_category category ON category.id = template.categ_id
              JOIN LATERAL (
                    SELECT plan.id AS plan_id, rule.rate
                      FROM care_commission_plan plan
                      JOIN care_commission_rule rule ON rule.plan_id = plan.id
                 LEFT JOIN product_category rule_category ON rule_category.id = rule.categ_id
                     WHERE plan.active
                       AND plan.company_id = line.company_id
                       AND move.invoice_date >= plan.date_from
                       AND (plan.date_to IS NULL OR move.invoice_date <= plan.date_to)
                       AND (
                            NOT EXISTS (SELECT 1 FROM care_commission_plan_res_users_rel people
                                         WHERE people.care_commission_plan_id = plan.id)
                            OR EXISTS (SELECT 1 FROM care_commission_plan_res_users_rel people
                                        WHERE people.care_commission_plan_id = plan.id
                                          AND people.res_users_id = COALESCE(line.commission_user_id, move.invoice_user_id))
                       )
                       AND (rule.product_id IS NULL OR rule.product_id = line.product_id)
                       AND (rule.categ_id IS NULL OR category.parent_path LIKE rule_category.parent_path || '%')
                  ORDER BY plan.date_from DESC, plan.id DESC,
                           rule.product_id IS NULL, LENGTH(rule_category.parent_path) DESC NULLS LAST, rule.id
                     LIMIT 1
              ) paid ON TRUE
             WHERE move.move_type IN ('out_invoice', 'out_refund')
               AND move.state = 'posted'
               AND line.display_type = 'product'
               AND COALESCE(line.commission_user_id, move.invoice_user_id) IS NOT NULL
            """
        )
