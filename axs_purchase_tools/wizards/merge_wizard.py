from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class AxsPurchaseMergeWizard(models.TransientModel):
    _name = 'axs.purchase.merge.wizard'
    _description = 'Merge Purchase Orders'

    order_ids = fields.Many2many('purchase.order', 'axs_purchase_merge_wizard_order_rel', 'wizard_id', 'order_id',
                                 string='Orders')
    partner_ids = fields.Many2many('res.partner', compute='_compute_partner_ids')
    partner_id = fields.Many2one('res.partner', 'Vendor', domain="[('id', 'in', partner_ids)]")
    merge_type = fields.Selection([('new', 'Merge into a new RFQ'), ('existing', 'Merge into one of the selected RFQs')],
                                  required=True, default='new')
    target_order_id = fields.Many2one('purchase.order', 'Target RFQ', domain="[('id', 'in', order_ids)]")
    other_action = fields.Selection(
        [('cancel', 'Cancel them'), ('delete', 'Delete them'), ('keep', 'Keep them unchanged')],
        'Other Orders', required=True, default='cancel')

    @api.depends('order_ids')
    def _compute_partner_ids(self):
        for wizard in self:
            wizard.partner_ids = wizard.order_ids.partner_id

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        ids = self.env.context.get('active_ids') if self.env.context.get('active_model') == 'purchase.order' else None
        if ids and 'order_ids' in fields_list and not res.get('order_ids'):
            res['order_ids'] = [(6, 0, ids)]
        orders = self.env['purchase.order'].browse(ids or [])
        if 'partner_id' in fields_list and orders:
            res['partner_id'] = orders[0].partner_id.id
        return res

    def _check(self):
        orders = self.order_ids
        if len(orders) < 2:
            raise UserError(_('Select at least two requests for quotation to merge.'))
        not_rfq = orders.filtered(lambda o: o.state not in ('draft', 'sent'))
        if not_rfq:
            raise UserError(_('Only requests for quotation can be merged: %s.') % ', '.join(not_rfq.mapped('name')))
        if len(orders.company_id) > 1 or len(orders.currency_id) > 1:
            raise UserError(_('The orders must belong to the same company and use the same currency.'))
        if not self.partner_id:
            raise UserError(_('Choose the vendor of the merged order.'))
        if self.merge_type == 'existing' and not self.target_order_id:
            raise UserError(_('Choose the RFQ to merge into.'))

    @staticmethod
    def _line_key(line):
        return (line.product_id.id, line[line._axs_uom_field()].id, round(line.price_unit, 6),
                round(line.discount or 0.0, 6), line.display_type or '', (line.name or '').strip(),
                tuple(sorted(line._axs_taxes().ids)))

    def action_merge(self):
        self.ensure_one()
        self._check()
        orders = self.order_ids
        if self.merge_type == 'new':
            first = orders.sorted('id')[0]
            target = first.copy({'order_line': [], 'partner_id': self.partner_id.id,
                                 'origin': ', '.join(orders.mapped('name'))})
            sources = orders
        else:
            target = self.target_order_id
            target.partner_id = self.partner_id
            sources = orders - target
        existing = {self._line_key(line): line for line in target.order_line if not line.display_type}
        for order in sources:
            for line in order.order_line:
                key = self._line_key(line)
                if not line.display_type and key in existing and float_compare(line.product_qty, 0, 6) > 0:
                    kept = existing[key]
                    kept.write({'product_qty': kept.product_qty + line.product_qty,
                                'price_unit': kept.price_unit, 'discount': kept.discount})
                else:
                    copy = line._axs_copy_to(target, line.product_qty)
                    if not line.display_type:
                        existing[key] = copy
        target.message_post(body=_('Merged from %s.') % ', '.join(sources.mapped('name')))
        others = orders - target
        if self.other_action in ('cancel', 'delete'):
            for order in others:
                order.message_post(body=_('Merged into %s.') % target.name)
            others.button_cancel()
            if self.other_action == 'delete':
                others.unlink()
        else:
            for order in others:
                order.message_post(body=_('Merged into %s.') % target.name)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'res_id': target.id,
            'view_mode': 'form',
            'target': 'current',
        }
