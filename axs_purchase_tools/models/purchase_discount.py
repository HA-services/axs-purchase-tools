# Odoo 16 has no discount on purchase lines: this file is loaded on Odoo 16 only.
from odoo import api, fields, models


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    discount = fields.Float('Discount (%)', digits='Discount', default=0.0)

    _sql_constraints = [('axs_discount_limit', 'CHECK (discount <= 100.0)', 'A discount cannot exceed 100%.')]

    def _convert_to_tax_base_line_dict(self):
        values = super()._convert_to_tax_base_line_dict()
        values['discount'] = self.discount
        return values

    @api.depends('discount')
    def _compute_amount(self):
        return super()._compute_amount()

    def _prepare_account_move_line(self, move=False):
        values = super()._prepare_account_move_line(move=move)
        values['discount'] = self.discount
        return values

    def _get_stock_move_price_unit(self):
        price = super()._get_stock_move_price_unit()
        if self.discount:
            price *= 1 - self.discount / 100.0
        return price


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    @api.depends('order_line.discount')
    def _amount_all(self):
        return super()._amount_all()
