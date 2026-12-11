from odoo import api, fields, models


def _price_history_lines(env, product_domain, company):
    mode = company.axs_po_price_history_states or 'both'
    if 'locked' in env['purchase.order']._fields:
        # Odoo 19 and later: a locked order is a confirmed order with the locked flag
        state_domain = {'both': [('order_id.state', '=', 'purchase')],
                        'purchase': [('order_id.state', '=', 'purchase'), ('order_id.locked', '=', False)],
                        'done': [('order_id.state', '=', 'purchase'), ('order_id.locked', '=', True)]}[mode]
    else:
        states = {'both': ['purchase', 'done'], 'purchase': ['purchase'], 'done': ['done']}[mode]
        state_domain = [('order_id.state', 'in', states)]
    return env['purchase.order.line'].search(
        product_domain + state_domain + [('display_type', '=', False),
                          ('company_id', '=', company.id)],
        order='id desc', limit=company.axs_po_price_history_limit or 10)


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    axs_price_history_ids = fields.Many2many(
        'purchase.order.line', compute='_compute_axs_price_history', string='Purchase Price History')

    @api.depends_context('company')
    def _compute_axs_price_history(self):
        for template in self:
            template.axs_price_history_ids = _price_history_lines(
                self.env, [('product_id.product_tmpl_id', '=', template.id)], self.env.company) \
                if template.id else False


class ProductProduct(models.Model):
    _inherit = 'product.product'

    axs_price_history_ids = fields.Many2many(
        'purchase.order.line', compute='_compute_axs_price_history', string='Purchase Price History')

    @api.depends_context('company')
    def _compute_axs_price_history(self):
        for product in self:
            product.axs_price_history_ids = _price_history_lines(
                self.env, [('product_id', '=', product.id)], self.env.company) if product.id else False
