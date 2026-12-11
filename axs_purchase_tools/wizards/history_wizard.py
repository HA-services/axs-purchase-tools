from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AxsPurchaseHistoryWizard(models.TransientModel):
    _name = 'axs.purchase.history.wizard'
    _description = 'Purchase Order History'

    order_id = fields.Many2one('purchase.order', required=True, readonly=True)
    partner_id = fields.Many2one(related='order_id.partner_id')
    line_ids = fields.One2many('axs.purchase.history.wizard.line', 'wizard_id', 'Previous Lines')
    limit = fields.Integer('Last Orders', readonly=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        order = self.env['purchase.order'].browse(res.get('order_id') or self.env.context.get('default_order_id'))
        if order:
            limit = order.company_id.axs_po_history_limit or 5
            res['limit'] = limit
            previous = self.env['purchase.order'].search([
                ('partner_id', 'child_of', order.partner_id.commercial_partner_id.id),
                ('state', 'in', ('purchase', 'done')), ('id', '!=', order.id),
                ('company_id', '=', order.company_id.id)], order='date_order desc, id desc', limit=limit)
            if 'line_ids' in fields_list:
                res['line_ids'] = [(0, 0, {'source_line_id': line.id, 'quantity': line.product_qty})
                                   for po in previous for line in po.order_line if not line.display_type]
        return res

    def _check_order(self):
        if self.order_id.state not in ('draft', 'sent'):
            raise UserError(_('Reorder is available on requests for quotation.'))

    def _reorder(self, lines):
        self._check_order()
        PurchaseLine = self.env['purchase.order.line']
        uom_field = PurchaseLine._axs_uom_field()
        values = []
        for line in lines:
            source = line.source_line_id
            values.append({
                'order_id': self.order_id.id,
                'product_id': source.product_id.id,
                'name': source.name,
                'product_qty': line.quantity,
                uom_field: source[uom_field].id,
                'price_unit': source.price_unit,
                'discount': source.discount,
                'date_planned': self.order_id.date_planned or fields.Datetime.now(),
            })
        PurchaseLine.create(values)
        lines.write({'added': True})

    def action_reorder_selected(self):
        lines = self.line_ids.filtered('selected')
        if not lines:
            raise UserError(_('Tick the lines to reorder.'))
        self._reorder(lines)
        return {'type': 'ir.actions.act_window_close'}

    def action_reorder_all(self):
        if not self.line_ids:
            raise UserError(_('This vendor has no confirmed orders yet.'))
        self._reorder(self.line_ids)
        return {'type': 'ir.actions.act_window_close'}

    def _reopen(self):
        return {
            'name': _('Order History'),
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }


class AxsPurchaseHistoryWizardLine(models.TransientModel):
    _name = 'axs.purchase.history.wizard.line'
    _description = 'Purchase Order History Line'
    _order = 'id'

    wizard_id = fields.Many2one('axs.purchase.history.wizard', required=True, ondelete='cascade')
    source_line_id = fields.Many2one('purchase.order.line', required=True, ondelete='cascade')
    source_order_id = fields.Many2one(related='source_line_id.order_id', string='Order')
    date_order = fields.Datetime(related='source_line_id.order_id.date_order', string='Order Date')
    product_id = fields.Many2one(related='source_line_id.product_id')
    price_unit = fields.Float(related='source_line_id.price_unit', string='Unit Price')
    ordered_qty = fields.Float(related='source_line_id.product_qty', string='Ordered')
    quantity = fields.Float('Quantity to Order', digits='Product Unit of Measure')
    selected = fields.Boolean()
    added = fields.Boolean(readonly=True)

    def action_reorder(self):
        self.ensure_one()
        self.wizard_id._reorder(self)
        return self.wizard_id._reopen()
