from odoo import api, fields, models


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    axs_selected = fields.Boolean('Selected', copy=False,
                                  help='Tick lines to split or extract them into another request for quotation.')

    @api.model
    def _axs_uom_field(self):
        for name in ('product_uom_id', 'uom_id', 'product_uom'):
            if name in self._fields:
                return name
        return 'product_uom'

    def _axs_taxes(self):
        return self['tax_ids'] if 'tax_ids' in self._fields else self['taxes_id']

    def _axs_copy_to(self, order, quantity):
        """Copy the line to another order with the given quantity, keeping price and discount."""
        self.ensure_one()
        return self.copy({'order_id': order.id, 'product_qty': quantity, 'price_unit': self.price_unit,
                          'discount': self.discount, 'axs_selected': False})
