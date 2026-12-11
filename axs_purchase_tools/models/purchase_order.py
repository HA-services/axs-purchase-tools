import base64
import io
import re
from urllib.parse import quote

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

try:
    import xlsxwriter
except ImportError:  # pragma: no cover
    xlsxwriter = None

EDITABLE_STATES = ('draft', 'sent')


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    active = fields.Boolean(default=True, tracking=True)
    axs_tag_ids = fields.Many2many('axs.purchase.tag', 'axs_purchase_order_tag_rel', 'order_id', 'tag_id',
                                   string='Tags')
    axs_template_id = fields.Many2one(
        'axs.purchase.template', 'Purchase Template', copy=False,
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        help='Adds the products of the template to the order.')
    # checklist
    axs_checklist_line_ids = fields.One2many('axs.purchase.checklist.line', 'order_id', 'Checklist', copy=False)
    axs_checklist_template_ids = fields.Many2many(
        'axs.purchase.checklist.template', 'axs_purchase_order_checklist_template_rel', 'order_id', 'template_id',
        string='Checklist Templates', copy=False)
    axs_checklist_progress = fields.Float('Checklist Progress', compute='_compute_axs_checklist', store=True,
                                          group_operator='avg')
    axs_checklist_complete = fields.Boolean('Checklist Complete', compute='_compute_axs_checklist', store=True)
    # revisions
    axs_revision_source_id = fields.Many2one('purchase.order', 'Revision Of', readonly=True, copy=False,
                                             index=True)
    axs_revision_ids = fields.One2many('purchase.order', 'axs_revision_source_id', 'Revisions')
    axs_revision_count = fields.Integer(compute='_compute_axs_counts')
    axs_revision_base = fields.Char('Revision Base', readonly=True, copy=False)
    # split and extract
    axs_split_source_id = fields.Many2one('purchase.order', 'Split From', readonly=True, copy=False, index=True)
    axs_split_kind = fields.Selection([('split', 'Split'), ('extract', 'Extracted')], readonly=True, copy=False)
    axs_split_ids = fields.One2many('purchase.order', 'axs_split_source_id', 'Split Orders')
    axs_split_count = fields.Integer(compute='_compute_axs_counts')
    axs_extract_count = fields.Integer(compute='_compute_axs_counts')
    # documents
    axs_document_ids = fields.One2many('axs.purchase.document', 'order_id', 'Documents')
    axs_document_count = fields.Integer(compute='_compute_axs_counts')
    # signature
    axs_signature_enabled = fields.Boolean(related='company_id.axs_po_signature')
    axs_signature = fields.Binary('Signature', copy=False, attachment=True)
    axs_signed_by = fields.Char('Signed By', copy=False)
    axs_signed_on = fields.Date('Signed On', copy=False)
    # report templates
    axs_report_template_ids = fields.Many2many(
        'axs.purchase.report.template', 'axs_purchase_order_report_template_rel', 'order_id', 'template_id',
        string='Report Templates', default=lambda self: self._axs_default_report_templates(),
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        help='Pages printed after the request for quotation or purchase order.')

    # ------------------------------------------------------------------ computes

    @api.depends('axs_checklist_line_ids.state')
    def _compute_axs_checklist(self):
        for order in self:
            lines = order.axs_checklist_line_ids.filtered(lambda l: l.state != 'cancel')
            done = len(lines.filtered(lambda l: l.state == 'done'))
            order.axs_checklist_progress = 100.0 * done / len(lines) if lines else 0.0
            order.axs_checklist_complete = bool(lines) and done == len(lines)

    def _compute_axs_counts(self):
        Order = self.with_context(active_test=False)
        groups = {}
        for field in ('axs_revision_source_id', 'axs_split_source_id'):
            groups[field] = {}
            for order in Order.search([(field, 'in', self.ids)]):
                key = (order[field].id, order.axs_split_kind if field == 'axs_split_source_id' else None)
                groups[field][key] = groups[field].get(key, 0) + 1
        documents = {}
        for doc in self.env['axs.purchase.document'].search([('order_id', 'in', self.ids)]):
            documents[doc.order_id.id] = documents.get(doc.order_id.id, 0) + 1
        for order in self:
            order.axs_revision_count = groups['axs_revision_source_id'].get((order.id, None), 0)
            order.axs_split_count = groups['axs_split_source_id'].get((order.id, 'split'), 0)
            order.axs_extract_count = groups['axs_split_source_id'].get((order.id, 'extract'), 0)
            order.axs_document_count = documents.get(order.id, 0)

    @api.model
    def _axs_default_report_templates(self):
        return self.env['axs.purchase.report.template'].search(
            [('auto_add', '=', True), '|', ('company_id', '=', False), ('company_id', '=', self.env.company.id)])

    def _axs_print_templates(self):
        """Report templates to print after this document, according to its state."""
        self.ensure_one()
        kind = 'rfq' if self.state in ('draft', 'sent', 'to approve') else 'po'
        return self.axs_report_template_ids.filtered(lambda t: t.print_on in ('both', kind))

    # ------------------------------------------------------------------ create, onchange

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        templates = self.env['axs.purchase.checklist.template'].search([('is_default', '=', True)])
        for order in orders:
            company_templates = templates.filtered(lambda t: not t.company_id or t.company_id == order.company_id)
            if company_templates - order.axs_checklist_template_ids:
                order.axs_checklist_template_ids = [(4, t.id) for t in company_templates]
            elif order.axs_checklist_template_ids:
                order.axs_checklist_line_ids = order._axs_checklist_line_commands(order.axs_checklist_template_ids)
        return orders

    def _axs_checklist_line_commands(self, templates):
        existing = self.axs_checklist_line_ids.checklist_id
        commands = []
        for item in templates.checklist_ids:
            if item not in existing:
                existing |= item
                commands.append((0, 0, {'checklist_id': item.id, 'description': item.description,
                                        'sequence': item.sequence}))
        return commands

    def write(self, vals):
        res = super().write(vals)
        if 'axs_checklist_template_ids' in vals:
            # items of newly selected checklist templates are added when the order is saved
            for order in self:
                commands = order._axs_checklist_line_commands(order.axs_checklist_template_ids)
                if commands:
                    order.axs_checklist_line_ids = commands
        return res

    def _axs_template_line_values(self, template):
        values = []
        for line in template.line_ids:
            vals = {
                'product_id': line.product_id.id,
                'product_qty': line.product_qty,
                'name': line.name or line.product_id.display_name,
                'date_planned': self.date_planned or fields.Datetime.now(),
            }
            uom = line.product_uom_id or line.product_id.uom_id
            vals[self.env['purchase.order.line']._axs_uom_field()] = uom.id
            if line.price_unit:
                vals['price_unit'] = line.price_unit
            if line.discount:
                vals['discount'] = line.discount
            values.append(vals)
        return values

    @api.onchange('axs_template_id')
    def _onchange_axs_template_id(self):
        if not self.axs_template_id:
            return
        values = self._axs_template_line_values(self.axs_template_id)
        late = [(vals.pop('price_unit', None), vals.pop('discount', None)) for vals in values]
        before = self.order_line
        self.order_line = [(0, 0, vals) for vals in values]
        # set prices and discounts after the vendor price computation of the new lines
        new_lines = self.order_line - before
        new_lines.mapped('price_unit')
        new_lines.mapped('discount')
        for line, (price, discount) in zip(new_lines, late):
            if price is not None:
                line.price_unit = price
            if discount is not None:
                line.discount = discount

    def action_axs_apply_template(self):
        """Add the template products to saved orders (keeps vendor prices when the template has none)."""
        for order in self:
            if order.state not in EDITABLE_STATES:
                raise UserError(_('Templates can only be applied to requests for quotation.'))
            if not order.axs_template_id:
                raise UserError(_('Choose a purchase template first.'))
            for vals in order._axs_template_line_values(order.axs_template_id):
                price, discount = vals.pop('price_unit', None), vals.pop('discount', None)
                line = self.env['purchase.order.line'].create(dict(vals, order_id=order.id))
                if price is not None:
                    line.price_unit = price
                if discount is not None:
                    line.discount = discount
        return True

    # ------------------------------------------------------------------ lines selection, split, merge

    def action_axs_tick_all(self):
        self.order_line.filtered(lambda l: not l.display_type).write({'axs_selected': True})
        return True

    def action_axs_untick_all(self):
        self.order_line.write({'axs_selected': False})
        return True

    def _axs_open_split(self, mode):
        self.ensure_one()
        if self.state not in EDITABLE_STATES:
            raise UserError(_('Only requests for quotation can be split or extracted.'))
        return {
            'name': _('Split RFQ') if mode == 'split' else _('Extract RFQ'),
            'type': 'ir.actions.act_window',
            'res_model': 'axs.purchase.split.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_order_id': self.id, 'default_mode': mode},
        }

    def action_axs_split(self):
        return self._axs_open_split('split')

    def action_axs_extract(self):
        return self._axs_open_split('extract')

    def _axs_open_orders(self, orders, name):
        action = {
            'name': name,
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'view_mode': 'tree,form',
            'domain': [('id', 'in', orders.ids)],
            'context': {'active_test': False, 'create': False},
        }
        if len(orders) == 1:
            action.update(view_mode='form', res_id=orders.id)
        return action

    def action_axs_view_splits(self):
        self.ensure_one()
        return self._axs_open_orders(self.axs_split_ids.filtered(lambda o: o.axs_split_kind == 'split'),
                                     _('Split Orders'))

    def action_axs_view_extracts(self):
        self.ensure_one()
        return self._axs_open_orders(self.axs_split_ids.filtered(lambda o: o.axs_split_kind == 'extract'),
                                     _('Extracted Orders'))

    def action_axs_view_revisions(self):
        self.ensure_one()
        return self._axs_open_orders(self.with_context(active_test=False).axs_revision_ids, _('Revisions'))

    def action_axs_merge(self):
        return {
            'name': _('Merge Purchase Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'axs.purchase.merge.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_order_ids': [(6, 0, self.ids)]},
        }

    # ------------------------------------------------------------------ archive, cancel, revision

    def _axs_check_group(self, xmlid, feature):
        if not self.env.su and not self.env.user.has_group(xmlid):
            raise UserError(_('You are not allowed to use %s.') % feature)

    def action_archive(self):
        self._axs_check_group('axs_purchase_tools.group_axs_po_archive', _('archiving of purchase orders'))
        return super().action_archive()

    def action_unarchive(self):
        self._axs_check_group('axs_purchase_tools.group_axs_po_archive', _('archiving of purchase orders'))
        return super().action_unarchive()

    def action_axs_cancel_wizard(self):
        self._axs_check_group('axs_purchase_tools.group_axs_po_cancel', _('advanced cancel'))
        return {
            'name': _('Cancel Purchase Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'axs.purchase.cancel.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_order_ids': [(6, 0, self.ids)]},
        }

    def action_axs_create_revision(self):
        self.ensure_one()
        self._axs_check_group('axs_purchase_tools.group_axs_po_revision', _('purchase revisions'))
        if self.state != 'cancel':
            raise UserError(_('Cancel the order before creating a revision.'))
        base = self.axs_revision_base or self.name
        number = self.with_context(active_test=False).search_count([('axs_revision_base', '=', base)]) + 1
        revision = self.copy({
            'name': '%s-R%02d' % (base, number),
            'axs_revision_source_id': self.id,
            'axs_revision_base': base,
            'origin': self.origin or self.name,
        })
        if self.company_id.axs_po_revision_chatter:
            for message in self.message_ids.sorted('id'):
                message.sudo().copy({'res_id': revision.id, 'model': revision._name})
        revision.message_post(body=_('Revision of %s.') % self.name)
        self.message_post(body=_('Revision %s created.') % revision.name)
        return self._axs_open_orders(revision, _('Revision'))

    # ------------------------------------------------------------------ followers

    def message_subscribe(self, partner_ids=None, subtype_ids=None):
        if partner_ids and self.env.context.get('axs_confirming'):
            for order in self:
                if order.company_id.axs_po_no_follow_vendor_confirm:
                    partner_ids = [pid for pid in partner_ids if pid != order.partner_id.id]
            if not partner_ids:
                return True
        return super().message_subscribe(partner_ids=partner_ids, subtype_ids=subtype_ids)

    def button_confirm(self):
        return super(PurchaseOrder, self.with_context(axs_confirming=True)).button_confirm()

    def message_post(self, **kwargs):
        if self.env.context.get('mark_rfq_as_sent') and len(self) == 1 \
                and self.company_id.axs_po_no_follow_vendor_send:
            self = self.with_context(mail_post_autofollow=False)
        return super(PurchaseOrder, self).message_post(**kwargs)

    def _message_auto_subscribe_followers(self, updated_values, default_subtype_ids):
        res = super()._message_auto_subscribe_followers(updated_values, default_subtype_ids)
        if updated_values.get('user_id') and self.company_id.axs_po_no_follow_user:
            user = self.env['res.users'].browse(updated_values['user_id'])
            res = [item for item in res if item[0] != user.partner_id.id]
        return res

    # ------------------------------------------------------------------ wizards opened from the order

    def _axs_wizard(self, model, name, extra=None):
        self.ensure_one()
        context = {'default_order_id': self.id}
        context.update(extra or {})
        return {
            'name': name,
            'type': 'ir.actions.act_window',
            'res_model': model,
            'view_mode': 'form',
            'target': 'new',
            'context': context,
        }

    def action_axs_history(self):
        self.ensure_one()
        if self.state not in EDITABLE_STATES:
            raise UserError(_('Reorder is available on requests for quotation.'))
        # saved at once, so that the Reorder button of each line works without saving the dialog first
        wizard = self.env['axs.purchase.history.wizard'].with_context(default_order_id=self.id).create({})
        return wizard._reopen()

    def action_axs_product_search(self):
        if self.state not in EDITABLE_STATES:
            raise UserError(_('Products can be added to requests for quotation only.'))
        return self._axs_wizard('axs.purchase.product.search', _('Select Products'))

    def action_axs_import_lines(self):
        self._axs_check_group('axs_purchase_tools.group_axs_po_import', _('imports'))
        if self.state not in EDITABLE_STATES:
            raise UserError(_('Lines can be imported into requests for quotation only.'))
        return self._axs_wizard('axs.purchase.import.wizard', _('Import Order Lines'), {'default_import_type': 'lines'})

    def action_axs_view_documents(self):
        self.ensure_one()
        return {
            'name': _('Documents'),
            'type': 'ir.actions.act_window',
            'res_model': 'axs.purchase.document',
            'view_mode': 'kanban,list,form',
            'domain': [('order_id', '=', self.id)],
            'context': {'default_order_id': self.id},
        }

    # ------------------------------------------------------------------ whatsapp

    def _axs_whatsapp_message(self):
        self.ensure_one()
        kind = _('Request for Quotation') if self.state in ('draft', 'sent', 'to approve') else _('Purchase Order')
        lines = [_('Dear %s,') % (self.partner_id.name or ''), '',
                 _('Here is our %s %s.') % (kind, self.name), '']
        for line in self.order_line.filtered(lambda l: not l.display_type):
            lines.append('- %s: %s %s' % (line.product_id.display_name or line.name, line.product_qty,
                                          line[line._axs_uom_field()].name or ''))
        lines += ['', _('Total: %s') % self._axs_format_amount(self.amount_total)]
        if self.company_id.axs_po_whatsapp_report_url:
            lines += ['', _('View it here: %s') % (self.get_base_url() + self.get_portal_url())]
        if self.env.user.axs_whatsapp_signature:
            lines += ['', self.env.user.axs_whatsapp_signature]
        return '\n'.join(lines)

    def _axs_format_amount(self, amount):
        currency = self.currency_id
        value = '{:,.{prec}f}'.format(amount, prec=currency.decimal_places)
        return '%s %s' % (currency.symbol, value) if currency.position == 'before' else '%s %s' % (
            value, currency.symbol)

    def _axs_whatsapp_number(self):
        self.ensure_one()
        partner = self.partner_id
        number = (partner.mobile if 'mobile' in partner._fields else False) or partner.phone or ''
        return number

    @api.model
    def _axs_whatsapp_url(self, number, message):
        digits = re.sub(r'\D', '', number or '')
        if not digits:
            raise UserError(_('Enter a phone number with the country code.'))
        return 'https://wa.me/%s?text=%s' % (digits, quote(message or ''))

    def _axs_log_whatsapp(self, number, message):
        lines = [_('Sent by WhatsApp to %s:') % number] + (message or '').splitlines()
        self.message_post(body=Markup('<br/>').join(escape(line) for line in lines))

    def action_axs_whatsapp(self):
        self._axs_check_group('axs_purchase_tools.group_axs_po_whatsapp', _('WhatsApp'))
        return self._axs_wizard('axs.purchase.whatsapp.wizard', _('Send by WhatsApp'))

    def action_axs_whatsapp_direct(self):
        self.ensure_one()
        self._axs_check_group('axs_purchase_tools.group_axs_po_whatsapp', _('WhatsApp'))
        message = self._axs_whatsapp_message()
        url = self._axs_whatsapp_url(self._axs_whatsapp_number(), message)
        self._axs_log_whatsapp(self._axs_whatsapp_number(), message)
        return {'type': 'ir.actions.act_url', 'url': url, 'target': 'new'}

    # ------------------------------------------------------------------ excel

    def action_axs_excel_report(self):
        if not self:
            raise UserError(_('Select at least one order.'))
        if xlsxwriter is None:
            raise UserError(_('The Python library xlsxwriter is required.'))
        data = self._axs_excel_bytes()
        name = 'Purchase Orders.xlsx' if len(self) > 1 else '%s.xlsx' % self.name.replace('/', '-')
        attachment = self.env['ir.attachment'].create({
            'name': name,
            'raw': data,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {'type': 'ir.actions.act_url', 'url': '/web/content/%s?download=true' % attachment.id,
                'target': 'self'}

    def _axs_excel_bytes(self):
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {'in_memory': True})
        title = book.add_format({'bold': True, 'font_size': 16, 'font_color': '#3b2e5a'})
        label = book.add_format({'bold': True, 'font_color': '#5f6b7a'})
        head = book.add_format({'bold': True, 'bg_color': '#ece8f4', 'border': 1, 'border_color': '#c9c2da'})
        cell = book.add_format({'border': 1, 'border_color': '#dee2e6', 'valign': 'top', 'text_wrap': True})
        num = book.add_format({'border': 1, 'border_color': '#dee2e6', 'num_format': '#,##0.00', 'valign': 'top'})
        total = book.add_format({'bold': True, 'num_format': '#,##0.00', 'top': 1})
        used = set()
        for order in self:
            sheet_name = re.sub(r'[\[\]:*?/\\]', '-', order.name)[:31]
            base, index = sheet_name, 2
            while sheet_name.lower() in used:
                suffix = '-%d' % index
                sheet_name, index = base[:31 - len(suffix)] + suffix, index + 1
            used.add(sheet_name.lower())
            sheet = book.add_worksheet(sheet_name)
            sheet.set_landscape()
            sheet.set_paper(9)
            sheet.fit_to_pages(1, 0)
            sheet.set_column(0, 0, 30)
            sheet.set_column(1, 1, 36)
            sheet.set_column(2, 7, 12)
            kind = _('Request for Quotation') if order.state in ('draft', 'sent', 'to approve') \
                else _('Purchase Order')
            sheet.write(0, 0, '%s %s' % (kind, order.name), title)
            sheet.write(1, 0, order.company_id.name)
            info = [(_('Vendor'), order.partner_id.display_name or ''),
                    (_('Vendor Reference'), order.partner_ref or ''),
                    (_('Order Date'), fields.Datetime.to_string(order.date_order) if order.date_order else ''),
                    (_('Buyer'), order.user_id.name or ''),
                    (_('Currency'), order.currency_id.name)]
            for row, (key, value) in enumerate(info, start=3):
                sheet.write(row, 0, key, label)
                sheet.write(row, 1, value)
            row = 9
            headers = [_('Product'), _('Description'), _('Quantity'), _('Unit'), _('Unit Price'), _('Disc. %'),
                       _('Taxes'), _('Subtotal')]
            for col, text in enumerate(headers):
                sheet.write(row, col, text, head)
            for line in order.order_line:
                row += 1
                if line.display_type:
                    sheet.merge_range(row, 0, row, 7, line.name or '', head if line.display_type == 'line_section'
                                      else cell)
                    continue
                sheet.write(row, 0, line.product_id.display_name or '', cell)
                sheet.write(row, 1, line.name or '', cell)
                sheet.write_number(row, 2, line.product_qty, num)
                sheet.write(row, 3, line[line._axs_uom_field()].name or '', cell)
                sheet.write_number(row, 4, line.price_unit, num)
                sheet.write_number(row, 5, line.discount or 0.0, num)
                sheet.write(row, 6, ', '.join(line._axs_taxes().mapped('name')), cell)
                sheet.write_number(row, 7, line.price_subtotal, num)
            row += 2
            for text, amount in ((_('Untaxed Amount'), order.amount_untaxed), (_('Taxes'), order.amount_tax),
                                 (_('Total'), order.amount_total)):
                sheet.write(row, 6, text, label)
                sheet.write_number(row, 7, amount, total)
                row += 1
        book.close()
        return output.getvalue()
