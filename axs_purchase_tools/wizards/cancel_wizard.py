from odoo import _, fields, models
from odoo.exceptions import UserError


class AxsPurchaseCancelWizard(models.TransientModel):
    _name = 'axs.purchase.cancel.wizard'
    _description = 'Cancel Purchase Orders'

    order_ids = fields.Many2many('purchase.order', 'axs_purchase_cancel_wizard_order_rel', 'wizard_id', 'order_id',
                                 string='Orders')
    mode = fields.Selection(
        [('cancel', 'Cancel'), ('draft', 'Cancel and set to draft'), ('delete', 'Cancel and delete')],
        required=True, default='cancel')
    cancel_bills = fields.Boolean(
        'Cancel Bills and Payments',
        help='Posted vendor bills are reset and cancelled, and their payments are cancelled too.')
    reason = fields.Text()

    def _cancel_bills(self, orders):
        bills = orders.invoice_ids.filtered(lambda m: m.state != 'cancel')
        payments = self.env['account.payment']
        for bill in bills.filtered(lambda m: m.state == 'posted'):
            payments |= bill._get_reconciled_payments()
        for payment in payments.filtered(lambda p: p.state not in ('cancel', 'canceled')):
            if payment.state != 'draft':
                payment.action_draft()
            payment.action_cancel()
        posted = bills.filtered(lambda m: m.state == 'posted')
        if posted:
            posted.button_draft()
        bills.filtered(lambda m: m.state == 'draft').button_cancel()

    def action_apply(self):
        self.ensure_one()
        self.order_ids._axs_check_group('axs_purchase_tools.group_axs_po_cancel', _('advanced cancel'))
        orders = self.order_ids
        if not orders:
            raise UserError(_('Select at least one order.'))
        if self.cancel_bills:
            self._cancel_bills(orders)
        names = orders.mapped('name')
        for order in orders:
            note = _('Cancelled.')
            if self.reason:
                note += ' ' + _('Reason: %s') % self.reason
            order.message_post(body=note)
        orders.filtered(lambda o: o.state != 'cancel').button_cancel()
        if self.mode == 'draft':
            orders.button_draft()
        elif self.mode == 'delete':
            orders.unlink()
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {'title': _('Orders deleted'), 'message': ', '.join(names), 'type': 'success',
                           'sticky': False, 'next': {'type': 'ir.actions.act_window_close'}},
            }
        return {'type': 'ir.actions.act_window_close'}
