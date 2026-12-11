from odoo import _, api, fields, models
from odoo.exceptions import UserError

DEFAULT_FIELDS = ('name', 'default_code', 'barcode', 'categ_id')
OPERATORS = [('ilike', 'contains'), ('not ilike', 'does not contain'), ('=', 'is equal to'),
             ('!=', 'is not equal to'), ('>', 'greater than'), ('<', 'less than'),
             ('>=', 'greater or equal'), ('<=', 'less or equal')]
TEXT_TYPES = ('char', 'text', 'selection', 'many2one')
NUMBER_TYPES = ('float', 'integer', 'monetary')


class AxsPurchaseProductSearch(models.TransientModel):
    _name = 'axs.purchase.product.search'
    _description = 'Select Products for a Purchase Order'

    order_id = fields.Many2one('purchase.order', required=True, readonly=True)
    allowed_field_ids = fields.Many2many('ir.model.fields', compute='_compute_allowed_field_ids')
    criterion_ids = fields.One2many('axs.purchase.product.search.criterion', 'wizard_id', 'Filters')
    attribute_value_ids = fields.Many2many(
        'product.attribute.value', 'axs_purchase_product_search_value_rel', 'wizard_id', 'value_id',
        string='Attribute Values', help='Products must have all of these attribute values.')
    vendor_only = fields.Boolean('Products of This Vendor Only')
    default_quantity = fields.Float('Quantity', default=1.0, digits='Product Unit of Measure')
    result_ids = fields.One2many('axs.purchase.product.search.result', 'wizard_id', 'Products Found')
    result_count = fields.Integer(compute='_compute_result_count')
    searched = fields.Boolean()

    @api.depends('order_id')
    def _compute_allowed_field_ids(self):
        for wizard in self:
            wizard.allowed_field_ids = wizard._search_fields()

    @api.depends('result_ids')
    def _compute_result_count(self):
        for wizard in self:
            wizard.result_count = len(wizard.result_ids)

    def _search_fields(self):
        company = self.order_id.company_id or self.env.company
        configured = company.axs_po_search_field_ids
        if configured:
            return configured
        return self.env['ir.model.fields'].search([('model', '=', 'product.template'),
                                                   ('name', 'in', DEFAULT_FIELDS)])

    def _criterion_leaf(self, criterion):
        field = criterion.field_id
        name = field.name
        value = (criterion.value or '').strip()
        operator = criterion.operator
        if field.ttype == 'boolean':
            truth = value.lower() in ('1', 'true', 'yes', 'y')
            return [(name, '!=' if operator in ('!=', 'not ilike') else '=', truth)]
        if field.ttype in NUMBER_TYPES:
            try:
                number = float(value.replace(',', ''))
            except ValueError:
                raise UserError(_('Enter a number for %s.') % field.field_description)
            if operator in ('ilike', 'not ilike'):
                operator = '=' if operator == 'ilike' else '!='
            return [(name, operator, number)]
        if operator in ('>', '<', '>=', '<='):
            raise UserError(_('Use contains or equal to for %s.') % field.field_description)
        if field.ttype == 'selection' and operator in ('=', '!='):
            keys = [key for key, label in self.env['product.template']._fields[name]._description_selection(self.env)
                    if value.lower() in (key.lower(), str(label).lower())]
            return [(name, 'in' if operator == '=' else 'not in', keys)]
        return [(name, operator, value)]

    def _domain(self):
        domain = [('purchase_ok', '=', True), '|', ('company_id', '=', False),
                  ('company_id', '=', self.order_id.company_id.id)]
        allowed = self._search_fields()
        for criterion in self.criterion_ids.filtered('field_id'):
            if criterion.field_id not in allowed:
                raise UserError(_('Searching on %s is not enabled.') % criterion.field_id.field_description)
            if not (criterion.value or '').strip() and criterion.field_id.ttype != 'boolean':
                continue
            domain += [('product_tmpl_id.' + leaf[0], leaf[1], leaf[2]) for leaf in self._criterion_leaf(criterion)]
        for value in self.attribute_value_ids:
            domain.append(('product_template_attribute_value_ids.product_attribute_value_id', '=', value.id))
        if self.vendor_only:
            domain.append(('seller_ids.partner_id', 'child_of', self.order_id.partner_id.commercial_partner_id.id))
        return domain

    def _reopen(self):
        return {
            'name': _('Select Products'),
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_search(self):
        self.ensure_one()
        products = self.env['product.product'].search(self._domain(), limit=200, order='default_code, name, id')
        self.result_ids = [(5, 0, 0)] + [(0, 0, {'product_id': p.id, 'quantity': self.default_quantity or 1.0})
                                         for p in products]
        self.searched = True
        return self._reopen()

    def action_reset(self):
        self.write({'criterion_ids': [(5, 0, 0)], 'attribute_value_ids': [(5, 0, 0)],
                    'result_ids': [(5, 0, 0)], 'vendor_only': False, 'searched': False})
        return self._reopen()

    def _add(self, results):
        order = self.order_id
        if order.state not in ('draft', 'sent'):
            raise UserError(_('Products can be added to requests for quotation only.'))
        results = results.filtered(lambda r: r.quantity > 0)
        if not results:
            raise UserError(_('No product to add.'))
        uom_field = self.env['purchase.order.line']._axs_uom_field()
        self.env['purchase.order.line'].create([{
            'order_id': order.id,
            'product_id': result.product_id.id,
            'product_qty': result.quantity,
            uom_field: (result.product_id.uom_po_id if 'uom_po_id' in result.product_id._fields
                        else result.product_id.uom_id).id,
        } for result in results])
        return {'type': 'ir.actions.act_window_close'}

    def action_add_all(self):
        return self._add(self.result_ids)

    def action_add_selected(self):
        selected = self.result_ids.filtered('selected')
        if not selected:
            raise UserError(_('Tick the products to add.'))
        return self._add(selected)


class AxsPurchaseProductSearchCriterion(models.TransientModel):
    _name = 'axs.purchase.product.search.criterion'
    _description = 'Product Search Filter'

    wizard_id = fields.Many2one('axs.purchase.product.search', required=True, ondelete='cascade')
    field_id = fields.Many2one('ir.model.fields', 'Field', required=True, ondelete='cascade')
    operator = fields.Selection(OPERATORS, required=True, default='ilike')
    value = fields.Char()


class AxsPurchaseProductSearchResult(models.TransientModel):
    _name = 'axs.purchase.product.search.result'
    _description = 'Product Search Result'
    _order = 'id'

    wizard_id = fields.Many2one('axs.purchase.product.search', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', required=True, ondelete='cascade')
    default_code = fields.Char(related='product_id.default_code', string='Reference')
    standard_price = fields.Float(related='product_id.standard_price', string='Cost')
    quantity = fields.Float(digits='Product Unit of Measure', default=1.0)
    selected = fields.Boolean()
