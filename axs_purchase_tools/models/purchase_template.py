from odoo import api, fields, models


class AxsPurchaseTemplate(models.Model):
    _name = 'axs.purchase.template'
    _description = 'Purchase Order Template'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', 'Company', default=lambda self: self.env.company)
    partner_id = fields.Many2one(
        'res.partner', 'Vendor', help='Optional: the template is offered first for this vendor.')
    note = fields.Text('Description')
    line_ids = fields.One2many('axs.purchase.template.line', 'template_id', 'Products', copy=True)
    line_count = fields.Integer(compute='_compute_line_count', string='Product Count')

    @api.depends('line_ids')
    def _compute_line_count(self):
        for template in self:
            template.line_count = len(template.line_ids)


class AxsPurchaseTemplateLine(models.Model):
    _name = 'axs.purchase.template.line'
    _description = 'Purchase Order Template Line'
    _order = 'sequence, id'

    template_id = fields.Many2one('axs.purchase.template', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one('product.product', 'Product', required=True, domain=[('purchase_ok', '=', True)])
    name = fields.Text('Description')
    product_qty = fields.Float('Quantity', default=1.0, digits='Product Unit of Measure')
    product_uom_id = fields.Many2one('uom.uom', 'Unit')
    price_unit = fields.Float('Unit Price', digits='Product Price',
                              help='Leave empty to use the vendor price of the order.')
    discount = fields.Float('Discount (%)', digits='Discount')

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id:
            self.product_uom_id = self.product_id.uom_po_id if 'uom_po_id' in self.product_id._fields \
                else self.product_id.uom_id
            self.name = self.product_id.display_name
