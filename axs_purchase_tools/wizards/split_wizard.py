from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero


class AxsPurchaseSplitWizard(models.TransientModel):
    _name = 'axs.purchase.split.wizard'
    _description = 'Split or Extract RFQ'

    order_id = fields.Many2one('purchase.order', required=True, readonly=True)
    mode = fields.Selection([('split', 'Split'), ('extract', 'Extract')], required=True, default='split')
    target = fields.Selection([('new', 'New RFQ'), ('existing', 'Existing RFQ')], required=True, default='new')
    target_order_id = fields.Many2one(
        'purchase.order', 'Existing RFQ',
        domain="[('id', '!=', order_id), ('partner_id', '=', partner_id), ('state', 'in', ('draft', 'sent')), "
               "('company_id', '=', company_id), ('currency_id', '=', currency_id)]")
    partner_id = fields.Many2one(related='order_id.partner_id')
    company_id = fields.Many2one(related='order_id.company_id')
    currency_id = fields.Many2one(related='order_id.currency_id')
    line_ids = fields.One2many('axs.purchase.split.wizard.line', 'wizard_id', 'Lines')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        order = self.env['purchase.order'].browse(res.get('order_id') or self.env.context.get('default_order_id'))
        if order and 'line_ids' in fields_list:
            product_lines = order.order_line.filtered(lambda l: not l.display_type)
            selected = product_lines.filtered('axs_selected') or product_lines
            res['line_ids'] = [(0, 0, {'po_line_id': line.id, 'quantity': line.product_qty}) for line in selected]
        return res

    def action_apply(self):
        self.ensure_one()
        order = self.order_id
        if order.state not in ('draft', 'sent'):
            raise UserError(_('Only requests for quotation can be split or extracted.'))
        lines = self.line_ids.filtered(lambda l: not float_is_zero(l.quantity, precision_digits=6))
        if not lines:
            raise UserError(_('Enter a quantity on at least one line.'))
        for line in lines:
            if line.quantity < 0 or float_compare(line.quantity, line.po_line_id.product_qty, precision_digits=6) > 0:
                raise UserError(_('The quantity of %s must be between 0 and %s.') % (
                    line.po_line_id.product_id.display_name, line.po_line_id.product_qty))
        if self.target == 'existing':
            if not self.target_order_id:
                raise UserError(_('Choose the RFQ that receives the lines.'))
            target = self.target_order_id
        else:
            target = order.copy({
                'order_line': [],
                'axs_split_source_id': order.id,
                'axs_split_kind': self.mode,
                'origin': order.name,
                'axs_tag_ids': [(6, 0, order.axs_tag_ids.ids)],
            })
        reduce_source = self.mode == 'extract' or order.company_id.axs_po_split_reduce_source
        for line in lines:
            po_line = line.po_line_id
            quantity = po_line.product_qty if self.mode == 'extract' else line.quantity
            po_line._axs_copy_to(target, quantity)
            if reduce_source:
                remaining = po_line.product_qty - quantity
                if float_is_zero(remaining, precision_digits=6):
                    po_line.unlink()
                else:
                    po_line.write({'product_qty': remaining, 'price_unit': po_line.price_unit,
                                   'discount': po_line.discount})
        order.order_line.write({'axs_selected': False})
        verb = _('Split') if self.mode == 'split' else _('Extracted')
        order.message_post(body=_('%s to %s.') % (verb, target.name))
        target.message_post(body=_('%s from %s.') % (verb, order.name))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'res_id': target.id,
            'view_mode': 'form',
            'target': 'current',
        }


class AxsPurchaseSplitWizardLine(models.TransientModel):
    _name = 'axs.purchase.split.wizard.line'
    _description = 'Split RFQ Line'

    wizard_id = fields.Many2one('axs.purchase.split.wizard', required=True, ondelete='cascade')
    po_line_id = fields.Many2one('purchase.order.line', 'Order Line', required=True, ondelete='cascade')
    product_id = fields.Many2one(related='po_line_id.product_id')
    name = fields.Text(related='po_line_id.name', string='Description')
    ordered_qty = fields.Float(related='po_line_id.product_qty', string='Ordered')
    quantity = fields.Float('Quantity to Move', digits='Product Unit of Measure')
