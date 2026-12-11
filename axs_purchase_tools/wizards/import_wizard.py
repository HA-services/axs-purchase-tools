import base64
import csv
import datetime
import io

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None
try:
    import xlrd
except ImportError:  # pragma: no cover
    xlrd = None
try:
    import xlsxwriter
except ImportError:  # pragma: no cover
    xlsxwriter = None

COLUMNS = {
    'orders': ['Reference', 'Vendor', 'Vendor Reference', 'Order Date', 'Product', 'Description', 'Quantity',
               'Unit', 'Unit Price', 'Discount'],
    'lines': ['Product', 'Description', 'Quantity', 'Unit', 'Unit Price', 'Discount', 'Expected Date'],
    'checklists': ['Name', 'Description'],
}
SAMPLES = {
    'orders': [['IMP-001', 'Azure Interior', 'AZ-7781', '2026-01-15', 'FURN_7800', 'Desk combination', '4', 'Units',
                '450', '5'],
               ['IMP-001', 'Azure Interior', 'AZ-7781', '2026-01-15', 'FURN_0269', '', '10', 'Units', '', ''],
               ['IMP-002', 'Wood Corner', '', '2026-01-16', 'FURN_8888', '', '2', 'Units', '120', '']],
    'lines': [['FURN_7800', 'Desk combination', '4', 'Units', '450', '5', '2026-02-01'],
              ['FURN_0269', '', '10', 'Units', '', '', '']],
    'checklists': [['Quality certificate received', 'Ask the vendor for the certificate of conformity'],
                   ['Prices approved', '']],
}


class AxsPurchaseImportWizard(models.TransientModel):
    _name = 'axs.purchase.import.wizard'
    _description = 'Import Purchase Data'

    import_type = fields.Selection(
        [('orders', 'Purchase Orders'), ('lines', 'Order Lines'), ('checklists', 'Checklist Items')],
        required=True, default='orders')
    order_id = fields.Many2one('purchase.order', 'Purchase Order', readonly=True)
    file = fields.Binary('File')
    file_name = fields.Char()
    product_by = fields.Selection([('default_code', 'Internal Reference'), ('name', 'Name'), ('barcode', 'Barcode')],
                                  'Find Products By', default='default_code', required=True)
    confirm_orders = fields.Boolean('Confirm Imported Orders')
    state = fields.Selection([('draft', 'Draft'), ('done', 'Done')], default='draft')
    imported_count = fields.Integer(readonly=True)
    skipped_count = fields.Integer(readonly=True)
    result = fields.Html(readonly=True, sanitize=False)
    columns_help = fields.Char(compute='_compute_columns_help')

    @api.depends('import_type')
    def _compute_columns_help(self):
        for wizard in self:
            text = ', '.join(COLUMNS[wizard.import_type or 'orders'])
            if wizard.import_type == 'lines':
                text += _('; from column H, any order line field by technical name or label')
            elif wizard.import_type == 'orders':
                text += _('; from column K, any purchase order field by technical name or label')
            wizard.columns_help = text

    # ------------------------------------------------------------------ files

    def _read_rows(self):
        if not self.file:
            raise UserError(_('Choose a file to import.'))
        # Odoo 20 gives the content of binary fields, earlier versions give it in base64
        data = self.file.content if hasattr(self.file, 'content') else base64.b64decode(self.file)
        name = (self.file_name or '').lower()
        if name.endswith('.csv') or not name.endswith(('.xlsx', '.xls')):
            text = data.decode('utf-8-sig', errors='replace')
            dialect = csv.Sniffer().sniff(text.split('\n', 1)[0], delimiters=',;\t') if text.strip() else csv.excel
            rows = [row for row in csv.reader(io.StringIO(text), dialect)]
        elif name.endswith('.xlsx'):
            if openpyxl is None:
                raise UserError(_('The Python library openpyxl is required for .xlsx files.'))
            book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            rows = [list(row) for row in book.worksheets[0].iter_rows(values_only=True)]
        else:
            if xlrd is None:
                raise UserError(_('The Python library xlrd is required for .xls files.'))
            book = xlrd.open_workbook(file_contents=data)
            sheet = book.sheet_by_index(0)
            rows = []
            for r in range(sheet.nrows):
                row = []
                for c in range(sheet.ncols):
                    cell = sheet.cell(r, c)
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        row.append(datetime.datetime(*xlrd.xldate_as_tuple(cell.value, book.datemode)))
                    else:
                        row.append(cell.value)
                rows.append(row)
        rows = [[self._clean(v) for v in row] for row in rows]
        rows = [row for row in rows if any(v not in ('', None) for v in row)]
        if len(rows) < 2:
            raise UserError(_('The file has no data rows below the header.'))
        return rows[0], rows[1:]

    def _clean(self, value):
        if value is None:
            return ''
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        if isinstance(value, (datetime.datetime, datetime.date)):
            return value
        return str(value).strip()

    def _number(self, value, label):
        if value in ('', None):
            return None
        try:
            return float(str(value).replace(',', '').strip())
        except ValueError:
            raise ValidationError(_('%s must be a number, not "%s".') % (label, value))

    def _date(self, value, label):
        if value in ('', None):
            return None
        if isinstance(value, datetime.datetime):
            return value
        if isinstance(value, datetime.date):
            return datetime.datetime.combine(value, datetime.time())
        for fmt in ('%Y-%m-%d', '%Y-%m-%d %H:%M:%S', '%d/%m/%Y', '%m/%d/%Y', '%d.%m.%Y'):
            try:
                return datetime.datetime.strptime(str(value), fmt)
            except ValueError:
                continue
        raise ValidationError(_('%s "%s" is not a date (use YYYY-MM-DD).') % (label, value))

    # ------------------------------------------------------------------ lookups

    def _find_one(self, model, value, label, fields_to_try, extra_domain=None):
        value = str(value).strip()
        Model = self.env[model]
        for field in fields_to_try:
            records = Model.search([(field, '=ilike', value)] + (extra_domain or []), limit=2)
            if len(records) == 1:
                return records
            if len(records) > 1:
                raise ValidationError(_('%s "%s" matches several records.') % (label, value))
        raise ValidationError(_('%s "%s" was not found.') % (label, value))

    def _product_domain(self):
        company = self.order_id.company_id or self.env.company
        return [('purchase_ok', '=', True), '|', ('company_id', '=', False), ('company_id', '=', company.id)]

    def _prefetch_products(self, values):
        """Find the products of the file in one query (exact matches), the others are searched row by row."""
        values = list({str(v).strip() for v in values if v})
        cache = {}
        for product in self.env['product.product'].search(
                [(self.product_by, 'in', values)] + self._product_domain()):
            key = str(product[self.product_by] or '').strip()
            cache[key] = False if key in cache else product  # False: several products
        return cache

    def _product(self, value, cache=None):
        if not value:
            raise ValidationError(_('The product is missing.'))
        cache = cache or {}
        key = str(value).strip()
        if cache.get(key):
            return cache[key]
        return self._find_one('product.product', value, _('Product'), [self.product_by], self._product_domain())

    def _uom(self, value, product):
        if not value:
            return product.uom_po_id if 'uom_po_id' in product._fields else product.uom_id
        uom = self._find_one('uom.uom', value, _('Unit'), ['name'])
        if 'category_id' in uom._fields and uom.category_id != product.uom_id.category_id:
            raise ValidationError(_('The unit %s cannot be used for %s.') % (uom.name, product.display_name))
        return uom

    def _extra_values(self, model, header, row, start):
        """Columns after the standard ones: field technical name or label, value converted to the field type."""
        values = {}
        fields_by_key = {}
        for name, field in self.env[model]._fields.items():
            if field.store and not field.compute and field.type not in ('one2many', 'many2many', 'binary'):
                fields_by_key[name.lower()] = field
                fields_by_key[str(field.string).lower()] = field
        for index in range(start, len(header)):
            key = str(header[index] or '').strip().lower()
            if not key:
                continue
            field = fields_by_key.get(key)
            if not field:
                raise ValidationError(_('Column "%s" is not a field.') % header[index])
            raw = row[index] if index < len(row) else ''
            if raw in ('', None):
                continue
            values[field.name] = self._convert(field, raw)
        return values

    def _convert(self, field, raw):
        if field.type in ('float', 'monetary'):
            return self._number(raw, field.string)
        if field.type == 'integer':
            return int(self._number(raw, field.string))
        if field.type == 'boolean':
            return str(raw).strip().lower() in ('1', 'true', 'yes', 'y', 'x')
        if field.type == 'date':
            return self._date(raw, field.string).date()
        if field.type == 'datetime':
            return self._date(raw, field.string)
        if field.type == 'selection':
            for key, label in field._description_selection(self.env):
                if str(raw).strip().lower() in (str(key).lower(), str(label).lower()):
                    return key
            raise ValidationError(_('"%s" is not an option of %s.') % (raw, field.string))
        if field.type == 'many2one':
            names = [self.env[field.comodel_name]._rec_name or 'name']
            return self._find_one(field.comodel_name, raw, field.string, names).id
        return str(raw)

    # ------------------------------------------------------------------ imports

    def _line_values(self, product, description, quantity, unit, price, discount, planned):
        uom_field = self.env['purchase.order.line']._axs_uom_field()
        values = {
            'product_id': product.id,
            'product_qty': quantity if quantity is not None else 1.0,
            uom_field: self._uom(unit, product).id,
        }
        if description:
            values['name'] = description
        if planned:
            values['date_planned'] = planned
        if price is not None:
            values['price_unit'] = price
        if discount is not None:
            if not 0 <= discount <= 100:
                raise ValidationError(_('The discount must be between 0 and 100.'))
            values['discount'] = discount
        return values

    def _import_lines(self, header, rows):
        order = self.order_id
        if order.state not in ('draft', 'sent'):
            raise UserError(_('Lines can be imported into requests for quotation only.'))
        errors, valid = [], []
        cache = self._prefetch_products([row[0] for row in rows if row])
        for number, row in enumerate(rows, start=2):
            row = row + [''] * (7 - len(row))
            try:
                product = self._product(row[0], cache)
                values = self._line_values(
                    product, row[1], self._number(row[2], _('Quantity')), row[3],
                    self._number(row[4], _('Unit Price')), self._number(row[5], _('Discount')),
                    self._date(row[6], _('Expected Date')))
                values.update(self._extra_values('purchase.order.line', header, row, 7))
                valid.append((number, dict(values, order_id=order.id)))
            except (ValidationError, UserError, ValueError) as error:
                errors.append((number, str(error.args[0] if error.args else error)))
        imported, create_errors = self._create_lines(valid)
        return imported, sorted(errors + create_errors)

    def _create_lines(self, valid):
        """Create the lines in one batch; when the database refuses the batch, row by row."""
        Line = self.env['purchase.order.line']
        if not valid:
            return 0, []
        try:
            with self.env.cr.savepoint():
                Line.create([values for _number, values in valid])
            return len(valid), []
        except Exception:  # noqa: BLE001 - retried row by row to report the faulty rows
            pass
        imported, errors = 0, []
        for number, values in valid:
            try:
                with self.env.cr.savepoint():
                    Line.create(values)
                imported += 1
            except Exception as error:  # noqa: BLE001
                errors.append((number, str(error.args[0] if error.args else error)))
        return imported, errors

    def _import_orders(self, header, rows):
        groups = {}
        cache = self._prefetch_products([row[4] for row in rows if len(row) > 4])
        for number, row in enumerate(rows, start=2):
            row = row + [''] * (10 - len(row))
            key = row[0] or 'row-%s' % number
            groups.setdefault(key, []).append((number, row))
        imported, errors = 0, []
        created = self.env['purchase.order']
        for key, group_rows in groups.items():
            first_number, first = group_rows[0]
            try:
                with self.env.cr.savepoint():
                    vendor = self._find_one('res.partner', first[1], _('Vendor'), ['name', 'ref'])
                    values = {'partner_id': vendor.id, 'partner_ref': first[2] or False}
                    date = self._date(first[3], _('Order Date'))
                    if date:
                        values['date_order'] = date
                    if first[0]:
                        values['origin'] = first[0]
                    values.update(self._extra_values('purchase.order', header, first, 10))
                    order = self.env['purchase.order'].create(values)
            except (ValidationError, UserError, ValueError) as error:
                errors.extend((n, str(error.args[0] if error.args else error)) for n, _row in group_rows)
                continue
            valid = []
            for number, row in group_rows:
                try:
                    product = self._product(row[4], cache)
                    line_values = self._line_values(
                        product, row[5], self._number(row[6], _('Quantity')), row[7],
                        self._number(row[8], _('Unit Price')), self._number(row[9], _('Discount')), None)
                    valid.append((number, dict(line_values, order_id=order.id)))
                except (ValidationError, UserError, ValueError) as error:
                    errors.append((number, str(error.args[0] if error.args else error)))
            lines_ok, create_errors = self._create_lines(valid)
            errors.extend(create_errors)
            if not lines_ok:
                order.unlink()
                continue
            created |= order
            imported += lines_ok
        if self.confirm_orders and created:
            created.button_confirm()
        return imported, sorted(errors), created

    def _import_checklists(self, header, rows):
        imported, errors = 0, []
        Checklist = self.env['axs.purchase.checklist']
        for number, row in enumerate(rows, start=2):
            row = row + ['', '']
            if not row[0]:
                errors.append((number, _('The name is missing.')))
                continue
            existing = Checklist.search([('name', '=ilike', row[0])], limit=1)
            if existing:
                existing.description = row[1] or existing.description
            else:
                Checklist.create({'name': row[0], 'description': row[1] or False})
            imported += 1
        return imported, errors

    def action_import(self):
        self.ensure_one()
        if self.import_type == 'checklists':
            if not self.env.user.has_group('purchase.group_purchase_manager'):
                raise UserError(_('Only purchase administrators can import checklist items.'))
        else:
            self.env['purchase.order']._axs_check_group('axs_purchase_tools.group_axs_po_import', _('imports'))
        header, rows = self._read_rows()
        created = self.env['purchase.order']
        if self.import_type == 'lines':
            if not self.order_id:
                raise UserError(_('Open the import from a purchase order.'))
            imported, errors = self._import_lines(header, rows)
        elif self.import_type == 'orders':
            imported, errors, created = self._import_orders(header, rows)
        else:
            imported, errors = self._import_checklists(header, rows)
        self.write({'state': 'done', 'imported_count': imported, 'skipped_count': len(errors),
                    'result': self._result_html(imported, errors, created)})
        return {
            'name': _('Import Result'),
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def _result_html(self, imported, errors, created):
        parts = [Markup('<p><strong>%s</strong></p>') % (_('%s rows imported.') % imported)]
        if created:
            parts.append(Markup('<p>%s</p>') % (_('Orders created: %s') % ', '.join(created.mapped('name'))))
        if errors:
            items = Markup('').join(Markup('<tr><td>%s</td><td>%s</td></tr>') % (row, escape(msg))
                                    for row, msg in errors)
            parts.append(Markup('<p class="text-danger"><strong>%s</strong></p>'
                                '<table class="table table-sm"><thead><tr><th>%s</th><th>%s</th></tr></thead>'
                                '<tbody>%s</tbody></table>') % (
                _('%s rows were not imported:') % len(errors), _('Row'), _('Reason'), items))
        return Markup('').join(parts)

    def action_view_orders(self):
        return {
            'name': _('Purchase Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'view_mode': 'list,form',
            'domain': [('create_date', '>=', self.create_date), ('create_uid', '=', self.env.uid)],
        }

    def _sample(self, kind):
        header, rows = COLUMNS[self.import_type], SAMPLES[self.import_type]
        if kind == 'csv':
            out = io.StringIO()
            writer = csv.writer(out)
            writer.writerow(header)
            writer.writerows(rows)
            return out.getvalue().encode(), 'text/csv'
        out = io.BytesIO()
        book = xlsxwriter.Workbook(out, {'in_memory': True})
        sheet = book.add_worksheet('Import')
        bold = book.add_format({'bold': True, 'bg_color': '#ece8f4'})
        for col, text in enumerate(header):
            sheet.write(0, col, text, bold)
            sheet.set_column(col, col, 18)
        for r, row in enumerate(rows, start=1):
            for col, value in enumerate(row):
                sheet.write(r, col, value)
        book.close()
        return out.getvalue(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

    def _download_sample(self, kind):
        self.ensure_one()
        data, mimetype = self._sample(kind)
        attachment = self.env['ir.attachment'].create({
            'name': 'sample_%s.%s' % (self.import_type, kind), 'raw': data,
            'mimetype': mimetype})
        return {'type': 'ir.actions.act_url', 'url': '/web/content/%s?download=true' % attachment.id, 'target': 'self'}

    def action_sample_csv(self):
        return self._download_sample('csv')

    def action_sample_xlsx(self):
        return self._download_sample('xlsx')
