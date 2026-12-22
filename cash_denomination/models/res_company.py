from odoo import api, models, fields


class ResCompany(models.Model):
    _inherit = 'res.company'

    counter_cash_journal_id = fields.Many2one(
        'account.journal',
        string='Counter Cash Journal',
        domain=[('type', '=', 'cash')],
        help='Cash journal for counter collections. Its default account is the Counter Cash Account.'
    )
    main_cash_journal_id = fields.Many2one(
        'account.journal',
        string='Main Cash Journal',
        domain=[('type', '=', 'cash')],
        help='Cash journal for main cash operations. Its default account is the Main Cash Account.'
    )

    @api.model
    def _care_place_cash_menu(self):
        """Enterprise replaces the Invoicing app with its own Accounting app, so follow it there."""
        accounting = self.env.ref("accountant.menu_accounting", raise_if_not_found=False)
        if accounting:
            self.env.ref("cash_denomination.menu_cash_management_root").parent_id = accounting
