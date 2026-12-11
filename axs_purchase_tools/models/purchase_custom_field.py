import re
from xml.sax.saxutils import quoteattr

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

FIELD_TYPES = [
    ('char', 'Text'),
    ('text', 'Multiline Text'),
    ('html', 'Formatted Text'),
    ('integer', 'Integer'),
    ('float', 'Decimal'),
    ('boolean', 'Checkbox'),
    ('date', 'Date'),
    ('datetime', 'Date and Time'),
    ('selection', 'Selection'),
    ('many2one', 'Link to a Record'),
    ('many2many', 'Links to Records'),
    ('binary', 'File'),
]

WIDGETS = [
    ('phone', 'Phone (text)'),
    ('email', 'Email (text)'),
    ('url', 'Link (text)'),
    ('float_time', 'Hours:minutes (decimal)'),
    ('percentage', 'Percentage (decimal)'),
    ('priority', 'Stars (selection)'),
    ('radio', 'Radio buttons (selection)'),
    ('boolean_toggle', 'Toggle (checkbox)'),
    ('many2many_tags', 'Tags (links to records)'),
    ('many2many_checkboxes', 'Checkboxes (links to records)'),
    ('many2many_binary', 'Attachments (links to records of Attachment)'),
    ('selection', 'Dropdown (link to a record)'),
    ('image', 'Image (file)'),
]

WIDGET_TYPES = {
    'phone': ('char',), 'email': ('char',), 'url': ('char',),
    'float_time': ('float',), 'percentage': ('float',),
    'priority': ('selection',), 'radio': ('selection', 'many2one'),
    'boolean_toggle': ('boolean',),
    'many2many_tags': ('many2many',), 'many2many_checkboxes': ('many2many',), 'many2many_binary': ('many2many',),
    'selection': ('many2one',), 'image': ('binary',),
}

# fields of the purchase order form after which a custom field can be placed
ANCHORS = [
    ('partner_id', 'Vendor'),
    ('partner_ref', 'Vendor Reference'),
    ('currency_id', 'Currency'),
    ('date_order', 'Order Deadline'),
    ('user_id', 'Buyer (Other Information tab)'),
    ('origin', 'Source Document (Other Information tab)'),
]

TAB_ANCHORS = [
    ('products', 'After the Products tab'),
    ('purchase_delivery_invoice', 'After the Other Information tab'),
]

FORM_FIELD_XPATH = "//form/sheet//field[@name='%s'][not(ancestor::field)]"


def _group_field(model):
    return 'group_ids' if 'group_ids' in model.env['ir.ui.view']._fields else 'groups_id'


class AxsPurchaseCustomTab(models.Model):
    _name = 'axs.purchase.custom.tab'
    _description = 'Purchase Order Custom Tab'
    _order = 'sequence, id'

    name = fields.Char('Technical Name', required=True, help='Lowercase letters, digits and underscores.')
    label = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    position = fields.Selection(TAB_ANCHORS, default='purchase_delivery_invoice', required=True)
    group_ids = fields.Many2many('res.groups', 'axs_purchase_custom_tab_group_rel', 'tab_id', 'group_id',
                                 string='Visible To', help='Leave empty to show the tab to everyone.')
    view_id = fields.Many2one('ir.ui.view', 'View', readonly=True, ondelete='set null')
    state = fields.Selection([('draft', 'Not Created'), ('done', 'Created')], default='draft', readonly=True)
    field_ids = fields.One2many('axs.purchase.custom.field', 'tab_id', 'Fields')

    _name_uniq = models.Constraint(
        'unique (name)',
        'A custom tab with this technical name already exists.',
    )

    @api.constrains('name')
    def _check_name(self):
        for tab in self:
            if not re.fullmatch(r'[a-z][a-z0-9_]*', tab.name or ''):
                raise ValidationError(_('The technical name may contain lowercase letters, digits and underscores.'))

    def _arch(self):
        self.ensure_one()
        return (
            '<data><xpath expr=%s position="after">'
            '<page string=%s name=%s><group name=%s/></page></xpath></data>'
        ) % (quoteattr("//notebook/page[@name='%s']" % self.position), quoteattr(self.label), quoteattr('axs_tab_%s' % self.name),
             quoteattr('axs_tab_%s_group' % self.name))

    def action_create_tab(self):
        self.env['axs.purchase.custom.field']._check_manager()
        for tab in self.filtered(lambda t: t.state == 'draft'):
            view = self.env['ir.ui.view'].sudo().create({
                'name': 'purchase.order.form.axs.tab.%s' % tab.name,
                'model': 'purchase.order',
                'inherit_id': self.env.ref('purchase.purchase_order_form').id,
                'priority': 90,
                'arch_db': tab._arch(),
                _group_field(self): [(6, 0, tab.group_ids.ids)],
            })
            tab.write({'view_id': view.id, 'state': 'done'})
        return True

    def action_remove_tab(self):
        self.env['axs.purchase.custom.field']._check_manager()
        for tab in self:
            if tab.field_ids.filtered(lambda f: f.state == 'done'):
                raise UserError(_('Remove the fields of tab "%s" first.') % tab.label)
            tab.view_id.sudo().unlink()
            tab.write({'state': 'draft'})
        return True

    def unlink(self):
        self.filtered(lambda t: t.state == 'done').action_remove_tab()
        return super().unlink()


class AxsPurchaseCustomField(models.Model):
    _name = 'axs.purchase.custom.field'
    _description = 'Purchase Order Custom Field'
    _order = 'sequence, id'

    name = fields.Char('Technical Name', required=True, default='x_',
                       help='Must start with x_ and contain lowercase letters, digits and underscores.')
    field_description = fields.Char('Label', required=True, translate=True)
    sequence = fields.Integer(default=10)
    ttype = fields.Selection(FIELD_TYPES, 'Type', required=True, default='char')
    widget = fields.Selection(WIDGETS, help='Optional display style. Only styles that fit the type are accepted.')
    selection_options = fields.Text(
        'Options', help='One option per line, as value:Label (for example draft:Draft). Used by Selection fields.')
    relation_model_id = fields.Many2one(
        'ir.model', 'Linked Model', ondelete='cascade', domain=[('transient', '=', False)])
    domain = fields.Char(default='[]', help='Filter for the linked records, for example [("active", "=", True)].')
    required = fields.Boolean()
    copied = fields.Boolean('Copy on Duplicate')
    tracking = fields.Boolean('Track Changes', help='Log changes of this field in the chatter.')
    help = fields.Text('Tooltip')
    position = fields.Selection([('after', 'After a field'), ('tab', 'In a custom tab')], default='after',
                                required=True)
    anchor = fields.Selection(ANCHORS, 'After Field', default='partner_ref')
    tab_id = fields.Many2one('axs.purchase.custom.tab', 'Tab', ondelete='restrict')
    group_ids = fields.Many2many('res.groups', 'axs_purchase_custom_field_group_rel', 'custom_field_id',
                                 'group_id', string='Visible To',
                                 help='Leave empty to show the field to everyone.')
    field_id = fields.Many2one('ir.model.fields', 'Field', readonly=True, ondelete='set null')
    view_id = fields.Many2one('ir.ui.view', 'View', readonly=True, ondelete='set null')
    state = fields.Selection([('draft', 'Not Created'), ('done', 'Created')], default='draft', readonly=True)

    _name_uniq = models.Constraint(
        'unique (name)',
        'A custom field with this technical name already exists.',
    )

    @api.constrains('name', 'ttype', 'widget', 'relation_model_id', 'position', 'tab_id', 'selection_options')
    def _check_definition(self):
        for rec in self:
            if not re.fullmatch(r'x_[a-z0-9_]+', rec.name or ''):
                raise ValidationError(_('The technical name must start with x_ and use lowercase letters, digits '
                                        'and underscores.'))
            if rec.widget and rec.ttype not in WIDGET_TYPES[rec.widget]:
                raise ValidationError(_('The display style %s does not fit the type %s.') % (
                    dict(WIDGETS)[rec.widget], dict(FIELD_TYPES)[rec.ttype]))
            if rec.widget == 'many2many_binary' and rec.relation_model_id.model != 'ir.attachment':
                raise ValidationError(_('The Attachments style needs Attachment as the linked model.'))
            if rec.ttype in ('many2one', 'many2many') and not rec.relation_model_id:
                raise ValidationError(_('Choose the linked model of %s.') % rec.field_description)
            if rec.ttype == 'selection' and not rec._selection_values():
                raise ValidationError(_('Enter at least one option for %s.') % rec.field_description)
            if rec.position == 'tab' and not rec.tab_id:
                raise ValidationError(_('Choose the tab of %s.') % rec.field_description)

    def _selection_values(self):
        values = []
        for line in (self.selection_options or '').splitlines():
            line = line.strip()
            if not line:
                continue
            key, _sep, label = line.partition(':')
            values.append((key.strip(), (label or key).strip()))
        return values

    @api.model
    def _check_manager(self):
        if not self.env.user.has_group('axs_purchase_tools.group_axs_po_custom_fields'):
            raise UserError(_('Only users allowed to manage purchase custom fields can do this.'))

    def _field_values(self):
        self.ensure_one()
        values = {
            'name': self.name,
            'field_description': self.field_description,
            'model_id': self.env.ref('purchase.model_purchase_order').id,
            'ttype': self.ttype,
            'required': self.required,
            'copied': self.copied,
            'help': self.help,
            'state': 'manual',
            'store': True,
        }
        if self.tracking and 'tracking' in self.env['ir.model.fields']._fields:
            values['tracking'] = 100
        if self.ttype in ('many2one', 'many2many'):
            values['relation'] = self.relation_model_id.model
            values['domain'] = self.domain or '[]'
            if self.ttype == 'many2one':
                values['on_delete'] = 'set null'
        if self.ttype == 'selection':
            values['selection_ids'] = [(0, 0, {'value': key, 'name': label, 'sequence': index})
                                       for index, (key, label) in enumerate(self._selection_values())]
        return values

    def _arch(self):
        self.ensure_one()
        attributes = 'name=%s' % quoteattr(self.name)
        if self.widget:
            attributes += ' widget=%s' % quoteattr(self.widget)
        if self.widget in ('selection', 'many2many_tags'):
            attributes += ' options="{\'no_create\': True}"'
        if self.position == 'tab':
            target = "//group[@name='axs_tab_%s_group']" % self.tab_id.name
            where = 'inside'
        else:
            target = FORM_FIELD_XPATH % self.anchor
            where = 'after'
        return '<data><xpath expr=%s position=%s><field %s/></xpath></data>' % (
            quoteattr(target), quoteattr(where), attributes)

    def action_create_field(self):
        self._check_manager()
        for rec in self.filtered(lambda r: r.state == 'draft'):
            if rec.position == 'tab' and rec.tab_id.state != 'done':
                rec.tab_id.action_create_tab()
            if self.env['ir.model.fields'].sudo().search_count(
                    [('model', '=', 'purchase.order'), ('name', '=', rec.name)]):
                raise UserError(_('The purchase order already has a field named %s.') % rec.name)
            field = self.env['ir.model.fields'].sudo().create(rec._field_values())
            view = self.env['ir.ui.view'].sudo().create({
                'name': 'purchase.order.form.axs.field.%s' % rec.name,
                'model': 'purchase.order',
                'inherit_id': self.env.ref('purchase.purchase_order_form').id,
                'priority': 99,
                'arch_db': rec._arch(),
                _group_field(self): [(6, 0, rec.group_ids.ids)],
            })
            rec.write({'field_id': field.id, 'view_id': view.id, 'state': 'done'})
        return True

    def action_remove_field(self):
        """Delete the field from purchase orders. Its values are lost."""
        self._check_manager()
        for rec in self.filtered(lambda r: r.state == 'done'):
            rec.view_id.sudo().unlink()
            rec.field_id.sudo().unlink()
            rec.write({'state': 'draft'})
        return True

    def unlink(self):
        self.filtered(lambda r: r.state == 'done').action_remove_field()
        return super().unlink()

    def write(self, vals):
        locked = {'name', 'ttype', 'relation_model_id', 'selection_options'}
        if locked & set(vals) and self.filtered(lambda r: r.state == 'done'):
            raise UserError(_('Remove the field before changing its technical name, type, options or linked model.'))
        res = super().write(vals)
        for rec in self.filtered(lambda r: r.state == 'done'):
            if {'field_description', 'help', 'required', 'copied'} & set(vals):
                rec.field_id.sudo().write({
                    'field_description': rec.field_description, 'help': rec.help,
                    'required': rec.required, 'copied': rec.copied})
            if {'widget', 'position', 'anchor', 'tab_id', 'group_ids'} & set(vals):
                rec.view_id.sudo().write({'arch_db': rec._arch(), _group_field(self): [(6, 0, rec.group_ids.ids)]})
        return res
