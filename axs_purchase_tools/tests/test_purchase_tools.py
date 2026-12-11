import base64
import io
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.release import version_info
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase

MAJOR = version_info[0]


class TestPurchaseToolsBase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=False, mail_notrack=False))
        cls.company = cls.env.company
        # start from the default configuration, whatever the database already contains
        tool_groups = cls.env['res.groups'].browse([cls.env.ref('axs_purchase_tools.%s' % xmlid).id for xmlid in (
            'group_axs_po_import', 'group_axs_po_archive', 'group_axs_po_cancel', 'group_axs_po_revision',
            'group_axs_po_document', 'group_axs_po_whatsapp', 'group_axs_po_receipt', 'group_axs_po_discount')])
        for xmlid in ('base.group_user', 'purchase.group_purchase_user'):
            cls.env.ref(xmlid).write({'implied_ids': [(3, group.id) for group in tool_groups]})
        cls.company.write({
            'axs_po_split_reduce_source': True, 'axs_po_history_limit': 5, 'axs_po_price_history_limit': 10,
            'axs_po_price_history_states': 'both', 'axs_po_no_follow_vendor_confirm': False,
            'axs_po_no_follow_vendor_send': False, 'axs_po_no_follow_user': False, 'axs_po_revision_chatter': False,
            'axs_po_signature': False, 'axs_po_doc_notify_days': 0, 'axs_po_search_field_ids': [(5, 0, 0)],
            'axs_po_whatsapp_report_url': False})
        cls.env['axs.purchase.checklist.template'].search([]).write({'is_default': False})
        cls.env['axs.purchase.report.template'].search([]).write({'auto_add': False})
        cls.env.user.axs_whatsapp_signature = False
        cls.vendor = cls.env['res.partner'].create({'name': 'AXS Test Vendor', 'email': 'vendor@example.com',
                                                    'phone': '+44 7700 900123'})
        cls.vendor2 = cls.env['res.partner'].create({'name': 'AXS Second Vendor'})
        cls.categ = cls.env['product.category'].create({'name': 'AXS Tools Category'})

        def product(name, code, cost):
            return cls.env['product.product'].create({
                'name': name, 'default_code': code, 'type': 'consu', 'standard_price': cost, 'list_price': cost * 2,
                'purchase_ok': True, 'categ_id': cls.categ.id, 'purchase_method': 'purchase', 'barcode': code + '99'})
        cls.p1 = product('AXS Steel Bolt', 'AXS-BOLT', 2.0)
        cls.p2 = product('AXS Copper Wire', 'AXS-WIRE', 15.0)
        cls.p3 = product('AXS Safety Gloves', 'AXS-GLOV', 4.0)
        cls.uom_field = cls.env['purchase.order.line']._axs_uom_field()
        cls.manager = cls.env.ref('base.user_admin')
        cls.user = cls.env['res.users'].create({
            'name': 'AXS Buyer', 'login': 'axs_buyer_test', 'email': 'buyer@example.com',
            ('group_ids' if MAJOR >= 19 else 'groups_id'): [(6, 0, [cls.env.ref('base.group_user').id,
                                                                    cls.env.ref('purchase.group_purchase_user').id])],
        })

    def rfq(self, lines, partner=None, **values):
        vals = {'partner_id': (partner or self.vendor).id, 'order_line': [
            (0, 0, {'product_id': p.id, 'product_qty': qty, 'price_unit': price}) for p, qty, price in lines]}
        vals.update(values)
        return self.env['purchase.order'].create(vals)

    def set_company(self, **values):
        self.company.write(values)


@tagged('post_install', '-at_install', 'axs_purchase_tools')
class TestPurchaseTools(TestPurchaseToolsBase):

    # ------------------------------------------------------------------ split, extract, merge

    def test_split_and_extract(self):
        order = self.rfq([(self.p1, 10, 3.0), (self.p2, 5, 20.0), (self.p3, 2, 5.0)])
        line1, line2, line3 = order.order_line
        line1.axs_selected = True
        wizard = self.env['axs.purchase.split.wizard'].with_context(default_order_id=order.id,
                                                                    default_mode='split').create({})
        self.assertEqual(wizard.line_ids.po_line_id, line1, 'only ticked lines are proposed')
        wizard.line_ids.quantity = 4
        action = wizard.action_apply()
        new = self.env['purchase.order'].browse(action['res_id'])
        self.assertEqual(new.axs_split_source_id, order)
        self.assertEqual(new.axs_split_kind, 'split')
        self.assertEqual(new.order_line.product_qty, 4)
        self.assertEqual(new.order_line.price_unit, 3.0)
        self.assertEqual(line1.product_qty, 6)
        self.assertEqual(line1.price_unit, 3.0, 'the price is kept when the quantity is reduced')
        self.assertFalse(line1.axs_selected)
        self.assertEqual(order.axs_split_count, 1)
        # too much quantity
        wizard = self.env['axs.purchase.split.wizard'].with_context(default_order_id=order.id,
                                                                    default_mode='split').create({})
        self.assertEqual(len(wizard.line_ids), 3, 'with nothing ticked, all lines are proposed')
        wizard.line_ids[0].quantity = 99
        with self.assertRaises(UserError):
            wizard.action_apply()
        # extract into the existing RFQ
        line2.axs_selected = True
        wizard = self.env['axs.purchase.split.wizard'].with_context(default_order_id=order.id,
                                                                    default_mode='extract').create({})
        wizard.write({'target': 'existing', 'target_order_id': new.id})
        wizard.action_apply()
        self.assertNotIn(self.p2, order.order_line.product_id)
        self.assertIn(self.p2, new.order_line.product_id)
        self.assertEqual(new.order_line.filtered(lambda l: l.product_id == self.p2).product_qty, 5)
        # split without reducing the source
        self.set_company(axs_po_split_reduce_source=False)
        wizard = self.env['axs.purchase.split.wizard'].with_context(default_order_id=order.id,
                                                                    default_mode='split').create({})
        wizard.line_ids.filtered(lambda l: l.po_line_id == line3).quantity = 1
        wizard.line_ids.filtered(lambda l: l.po_line_id != line3).quantity = 0
        wizard.action_apply()
        self.assertEqual(line3.product_qty, 2)
        # confirmed orders cannot be split
        order.button_confirm()
        with self.assertRaises(UserError):
            order.action_axs_split()

    def test_merge(self):
        a = self.rfq([(self.p1, 10, 3.0), (self.p2, 1, 20.0)])
        b = self.rfq([(self.p1, 5, 3.0), (self.p3, 2, 5.0)])
        c = self.rfq([(self.p1, 1, 2.5)], partner=self.vendor2)
        wizard = self.env['axs.purchase.merge.wizard'].with_context(
            active_model='purchase.order', active_ids=(a | b | c).ids).create({})
        self.assertEqual(wizard.partner_id, a.partner_id)
        self.assertEqual(wizard.partner_ids, self.vendor | self.vendor2)
        action = wizard.action_merge()
        merged = self.env['purchase.order'].browse(action['res_id'])
        bolts = merged.order_line.filtered(lambda l: l.product_id == self.p1)
        self.assertEqual(sorted(bolts.mapped('product_qty')), [1, 15], 'same price merged, other price kept apart')
        self.assertEqual(len(merged.order_line), 4)
        self.assertEqual(merged.partner_id, self.vendor)
        self.assertEqual(set((a | b | c).mapped('state')), {'cancel'})
        # merge into an existing RFQ and delete the others
        d = self.rfq([(self.p1, 1, 3.0)])
        e = self.rfq([(self.p1, 2, 3.0)])
        wizard = self.env['axs.purchase.merge.wizard'].create({
            'order_ids': [(6, 0, (d | e).ids)], 'partner_id': self.vendor.id, 'merge_type': 'existing',
            'target_order_id': d.id, 'other_action': 'delete'})
        wizard.action_merge()
        self.assertFalse(e.exists())
        self.assertEqual(d.order_line.product_qty, 3)
        # errors
        f = self.rfq([(self.p1, 1, 3.0)])
        wizard = self.env['axs.purchase.merge.wizard'].create({'order_ids': [(6, 0, f.ids)],
                                                               'partner_id': self.vendor.id})
        with self.assertRaises(UserError):
            wizard.action_merge()
        g = self.rfq([(self.p1, 1, 3.0)])
        g.button_confirm()
        wizard = self.env['axs.purchase.merge.wizard'].create({'order_ids': [(6, 0, (f | g).ids)],
                                                               'partner_id': self.vendor.id})
        with self.assertRaises(UserError):
            wizard.action_merge()

    # ------------------------------------------------------------------ cancel, revision, archive

    def _bill_and_pay(self, order):
        order.button_confirm()
        order.action_create_invoice()
        bill = order.invoice_ids
        bill.invoice_date = fields.Date.today()
        bill.action_post()
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=bill.ids).create({}).action_create_payments()
        return bill

    def test_cancel_wizard(self):
        order = self.rfq([(self.p1, 10, 3.0)])
        bill = self._bill_and_pay(order)
        payments = bill._get_reconciled_payments()
        self.assertTrue(payments)
        with self.assertRaises(UserError):
            order.button_cancel()
        wizard = self.env['axs.purchase.cancel.wizard'].create({
            'order_ids': [(6, 0, order.ids)], 'cancel_bills': True, 'mode': 'draft', 'reason': 'Wrong vendor'})
        wizard.action_apply()
        self.assertEqual(bill.state, 'cancel')
        self.assertTrue(set(payments.mapped('state')) <= {'cancel', 'canceled'})
        self.assertEqual(order.state, 'draft')
        self.assertIn('Wrong vendor', ' '.join(order.message_ids.mapped('body')))
        # cancel and delete
        other = self.rfq([(self.p2, 1, 20.0)])
        other.button_confirm()
        self.env['axs.purchase.cancel.wizard'].create({'order_ids': [(6, 0, other.ids)], 'mode': 'delete'}).action_apply()
        self.assertFalse(other.exists())
        # access
        third = self.rfq([(self.p2, 1, 20.0)])
        with self.assertRaises(UserError):
            third.with_user(self.user).action_axs_cancel_wizard()

    def test_revision_and_archive(self):
        order = self.rfq([(self.p1, 10, 3.0)])
        order.message_post(body='Negotiated with the vendor')
        with self.assertRaises(UserError):
            order.action_axs_create_revision()
        order.button_cancel()
        self.set_company(axs_po_revision_chatter=True)
        action = order.action_axs_create_revision()
        rev1 = self.env['purchase.order'].browse(action['res_id'])
        self.assertEqual(rev1.name, '%s-R01' % order.name)
        self.assertEqual(rev1.state, 'draft')
        self.assertEqual(rev1.axs_revision_source_id, order)
        self.assertIn('Negotiated with the vendor', ' '.join(rev1.message_ids.mapped('body')))
        rev1.button_cancel()
        rev2 = self.env['purchase.order'].browse(rev1.action_axs_create_revision()['res_id'])
        self.assertEqual(rev2.name, '%s-R02' % order.name)
        self.assertEqual(order.axs_revision_count, 1)
        # archive
        with self.assertRaises(UserError):
            order.with_user(self.user).action_archive()
        order.action_archive()
        self.assertFalse(order.active)
        self.assertNotIn(order, self.env['purchase.order'].search([('partner_id', '=', self.vendor.id)]))
        order.action_unarchive()
        self.assertTrue(order.active)

    # ------------------------------------------------------------------ checklist, templates, tags

    def test_checklist(self):
        item1 = self.env['axs.purchase.checklist'].create({'name': 'Certificate received'})
        item2 = self.env['axs.purchase.checklist'].create({'name': 'Prices approved', 'description': 'By manager'})
        item3 = self.env['axs.purchase.checklist'].create({'name': 'Samples tested'})
        self.env['axs.purchase.checklist.template'].create({
            'name': 'Default', 'is_default': True, 'checklist_ids': [(6, 0, (item1 | item2).ids)]})
        order = self.rfq([(self.p1, 1, 3.0)])
        self.assertEqual(order.axs_checklist_line_ids.checklist_id, item1 | item2)
        self.assertEqual(order.axs_checklist_line_ids.filtered(lambda l: l.checklist_id == item2).description,
                         'By manager')
        self.assertEqual(order.axs_checklist_progress, 0)
        order.axs_checklist_line_ids[0].action_done()
        self.assertEqual(order.axs_checklist_progress, 50)
        self.assertEqual(order.axs_checklist_line_ids[0].done_by_id, self.env.user)
        order.axs_checklist_line_ids[1].action_cancel()
        self.assertEqual(order.axs_checklist_progress, 100)
        self.assertTrue(order.axs_checklist_complete)
        self.assertIn(order, self.env['purchase.order'].search([('axs_checklist_complete', '=', True)]))
        extra = self.env['axs.purchase.checklist.template'].create({'name': 'Extra',
                                                                   'checklist_ids': [(6, 0, (item2 | item3).ids)]})
        with Form(order) as form:
            form.axs_checklist_template_ids.add(extra)
        self.assertEqual(len(order.axs_checklist_line_ids), 3, 'only the missing item is added')
        self.assertFalse(order.axs_checklist_complete)

    def test_purchase_template(self):
        template = self.env['axs.purchase.template'].create({
            'name': 'Monthly supplies',
            'line_ids': [(0, 0, {'product_id': self.p1.id, 'product_qty': 100, 'price_unit': 1.75}),
                         (0, 0, {'product_id': self.p3.id, 'product_qty': 4, 'discount': 10.0})]})
        self.assertEqual(template.line_count, 2)
        if MAJOR == 16:
            # the discount column is shown with the Discount on Purchase Lines setting
            self.env['res.config.settings'].create({'axs_tool_discount': True}).execute()
        form = Form(self.env['purchase.order'])
        form.partner_id = self.vendor
        form.axs_template_id = template
        order = form.save()
        bolts = order.order_line.filtered(lambda l: l.product_id == self.p1)
        self.assertEqual(bolts.product_qty, 100)
        self.assertEqual(bolts.price_unit, 1.75)
        gloves = order.order_line.filtered(lambda l: l.product_id == self.p3)
        self.assertEqual(gloves.discount, 10.0)
        # button on a saved order
        other = self.rfq([], axs_template_id=template.id)
        other.action_axs_apply_template()
        self.assertEqual(len(other.order_line), 2)
        self.assertEqual(other.order_line.filtered(lambda l: l.product_id == self.p1).price_unit, 1.75)

    def test_purchase_tags(self):
        urgent = self.env['axs.purchase.tag'].create({'name': 'Urgent'})
        project = self.env['axs.purchase.tag'].create({'name': 'Project X'})
        a = self.rfq([(self.p1, 1, 3.0)], axs_tag_ids=[(6, 0, urgent.ids)])
        b = self.rfq([(self.p1, 1, 3.0)])
        Wizard = self.env['axs.purchase.tag.wizard'].with_context(active_model='purchase.order', active_ids=(a | b).ids)
        Wizard.create({'mode': 'add', 'tag_ids': [(6, 0, project.ids)]}).action_apply()
        self.assertEqual(a.axs_tag_ids, urgent | project)
        self.assertEqual(b.axs_tag_ids, project)
        Wizard.create({'mode': 'remove', 'tag_ids': [(6, 0, urgent.ids)]}).action_apply()
        self.assertEqual(a.axs_tag_ids, project)
        Wizard.create({'mode': 'replace', 'tag_ids': [(6, 0, urgent.ids)]}).action_apply()
        self.assertEqual((a | b).axs_tag_ids, urgent)
        self.assertEqual(self.env['purchase.order'].search([('axs_tag_ids', 'in', urgent.ids)]), a | b)

    # ------------------------------------------------------------------ history, search

    def test_reorder_and_price_history(self):
        old1 = self.rfq([(self.p1, 10, 3.0), (self.p2, 2, 21.0)])
        old1.button_confirm()
        old2 = self.rfq([(self.p1, 20, 2.8)])
        old2.button_confirm()
        self.rfq([(self.p3, 1, 4.0)]).button_confirm()
        self.set_company(axs_po_history_limit=2)
        order = self.rfq([])
        wizard = self.env['axs.purchase.history.wizard'].browse(order.action_axs_history()['res_id'])
        self.assertEqual(wizard.order_id, order)
        self.assertEqual(wizard.limit, 2)
        self.assertEqual(len(wizard.line_ids.source_order_id), 2, 'only the last two orders')
        self.assertNotIn(old1, wizard.line_ids.source_order_id)
        line = wizard.line_ids.filtered(lambda l: l.product_id == self.p1)
        line.quantity = 7
        line.action_reorder()
        self.assertTrue(line.added)
        self.assertEqual(order.order_line.product_qty, 7)
        self.assertAlmostEqual(order.order_line.price_unit, 2.8)
        wizard.action_reorder_all()
        self.assertEqual(len(order.order_line), 3)
        with self.assertRaises(UserError):
            wizard.action_reorder_selected()
        # price history
        self.set_company(axs_po_price_history_limit=1, axs_po_price_history_states='both')
        self.env.invalidate_all()
        self.assertEqual(self.p1.product_tmpl_id.axs_price_history_ids.order_id, old2)
        self.set_company(axs_po_price_history_limit=10)
        self.env.invalidate_all()
        self.assertEqual(self.p1.axs_price_history_ids.order_id, old1 | old2)
        old2.button_lock() if MAJOR >= 19 else old2.button_done()
        self.set_company(axs_po_price_history_states='done')
        self.env.invalidate_all()
        self.assertEqual(self.p1.axs_price_history_ids.order_id, old2)

    def test_product_search(self):
        order = self.rfq([])
        Search = self.env['axs.purchase.product.search']
        wizard = Search.with_context(default_order_id=order.id).create({})
        name_field = self.env['ir.model.fields']._get('product.template', 'name')
        price_field = self.env['ir.model.fields']._get('product.template', 'standard_price')
        self.assertIn(name_field, wizard.allowed_field_ids)
        self.assertNotIn(price_field, wizard.allowed_field_ids)
        wizard.criterion_ids = [(0, 0, {'field_id': name_field.id, 'operator': 'ilike', 'value': 'AXS '})]
        wizard.action_search()
        self.assertEqual(wizard.result_ids.product_id, self.p1 | self.p2 | self.p3)
        # a field that is not enabled
        wizard.criterion_ids = [(0, 0, {'field_id': price_field.id, 'operator': '>', 'value': '3'})]
        with self.assertRaises(UserError):
            wizard.action_search()
        self.company.axs_po_search_field_ids = [(6, 0, (name_field | price_field).ids)]
        wizard.action_search()
        self.assertEqual(wizard.result_ids.product_id, self.p2 | self.p3)
        wizard.result_ids.filtered(lambda r: r.product_id == self.p2).write({'selected': True, 'quantity': 6})
        wizard.action_add_selected()
        self.assertEqual(order.order_line.product_id, self.p2)
        self.assertEqual(order.order_line.product_qty, 6)
        wizard.action_add_all()
        self.assertEqual(len(order.order_line), 3)
        wizard.action_reset()
        self.assertFalse(wizard.criterion_ids or wizard.result_ids)

    # ------------------------------------------------------------------ imports, excel

    def _import(self, kind, name, data, order=None, **values):
        wizard = self.env['axs.purchase.import.wizard'].create(dict(
            {'import_type': kind, 'file': base64.b64encode(data).decode(), 'file_name': name,
             'order_id': order.id if order else False}, **values))
        wizard.action_import()
        return wizard

    def test_import_lines_and_orders(self):
        order = self.rfq([])
        csv_data = ('Product,Description,Quantity,Unit,Unit Price,Discount,Expected Date,sequence\n'
                    'AXS-BOLT,Bolts M8,12,,1.5,10,2030-01-31,7\n'
                    'NOPE,,1,,,,,\n'
                    'AXS-WIRE,,abc,,,,,\n').encode()
        wizard = self._import('lines', 'lines.csv', csv_data, order)
        self.assertEqual(wizard.imported_count, 1, wizard.result)
        self.assertEqual(wizard.skipped_count, 2)
        self.assertIn('was not found', wizard.result)
        line = order.order_line
        self.assertEqual((line.product_id, line.product_qty, line.price_unit, line.discount, line.name),
                         (self.p1, 12, 1.5, 10, 'Bolts M8'))
        self.assertEqual(line.date_planned.date(), fields.Date.to_date('2030-01-31'))
        self.assertEqual(line.sequence, 7)
        # xlsx with an extra column and product found by barcode
        import openpyxl
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(['Product', 'Description', 'Quantity', 'Unit', 'Unit Price', 'Discount', 'Expected Date',
                      'not_a_field'])
        sheet.append(['AXS-GLOV99', '', 3, '', 4.25, None, None, 'x'])
        sheet = book.create_sheet('ignored')
        out = io.BytesIO()
        book.save(out)
        wizard = self._import('lines', 'lines.xlsx', out.getvalue(), order, product_by='barcode')
        self.assertEqual(wizard.skipped_count, 1)
        self.assertIn('is not a field', wizard.result)
        # orders
        csv_data = ('Reference,Vendor,Vendor Reference,Order Date,Product,Description,Quantity,Unit,Unit Price,'
                    'Discount\n'
                    'IMP-1,AXS Test Vendor,REF-9,2030-02-01,AXS-BOLT,,5,,2.0,\n'
                    'IMP-1,AXS Test Vendor,REF-9,2030-02-01,AXS-WIRE,,1,,19.0,5\n'
                    'IMP-2,Unknown Vendor,,,AXS-BOLT,,1,,,\n'
                    'IMP-3,AXS Second Vendor,,,AXS-GLOV,,2,,,\n').encode()
        before = self.env['purchase.order'].search_count([])
        wizard = self._import('orders', 'orders.csv', csv_data, confirm_orders=True)
        self.assertEqual(wizard.imported_count, 3)
        self.assertEqual(wizard.skipped_count, 1)
        self.assertEqual(self.env['purchase.order'].search_count([]), before + 2)
        imp1 = self.env['purchase.order'].search([('origin', '=', 'IMP-1')])
        self.assertEqual(imp1.partner_ref, 'REF-9')
        self.assertEqual(len(imp1.order_line), 2)
        self.assertEqual(imp1.order_line.filtered(lambda l: l.product_id == self.p2).discount, 5)
        self.assertIn(imp1.state, ('purchase', 'to approve'))
        # checklists
        wizard = self._import('checklists', 'items.csv', b'Name,Description\nDocs checked,All documents\n,\n')
        self.assertEqual(wizard.imported_count, 1)
        self.assertTrue(self.env['axs.purchase.checklist'].search([('name', '=', 'Docs checked')]))
        # samples
        for action in (wizard.action_sample_csv(), wizard.action_sample_xlsx()):
            self.assertTrue(action['url'].startswith('/web/content/'))
        # access
        with self.assertRaises(UserError):
            self.env['axs.purchase.import.wizard'].with_user(self.user).create({
                'import_type': 'orders', 'file': base64.b64encode(csv_data).decode(), 'file_name': 'o.csv'}).action_import()

    def test_excel_report(self):
        a = self.rfq([(self.p1, 10, 3.0), (self.p2, 2, 21.0)])
        b = self.rfq([(self.p3, 1, 4.0)])
        b.button_confirm()
        action = (a | b).action_axs_excel_report()
        attachment = self.env['ir.attachment'].browse(int(action['url'].split('/')[3].split('?')[0]))
        import openpyxl
        raw = attachment.raw
        book = openpyxl.load_workbook(io.BytesIO(raw.content if hasattr(raw, 'content') else raw))
        self.assertEqual(book.sheetnames, [a.name, b.name])
        sheet = book[a.name]
        self.assertEqual(sheet['A1'].value, 'Request for Quotation %s' % a.name)
        self.assertEqual(sheet['A11'].value, self.p1.display_name)
        self.assertEqual(sheet['C11'].value, 10)
        self.assertEqual(book[b.name]['A1'].value, 'Purchase Order %s' % b.name)

    # ------------------------------------------------------------------ whatsapp, followers, documents

    def test_whatsapp(self):
        order = self.rfq([(self.p1, 10, 3.0)])
        self.env.user.axs_whatsapp_signature = 'Sam from Purchasing'
        self.set_company(axs_po_whatsapp_report_url=True)
        message = order._axs_whatsapp_message()
        self.assertIn(order.name, message)
        self.assertIn('AXS Steel Bolt', message)
        self.assertIn('Sam from Purchasing', message)
        self.assertIn('/my/purchase/%s' % order.id, message)
        action = order.action_axs_whatsapp_direct()
        self.assertTrue(action['url'].startswith('https://wa.me/447700900123?text='))
        self.assertIn('Sent by WhatsApp', order.message_ids[0].body)
        wizard = self.env['axs.purchase.whatsapp.wizard'].with_context(default_order_id=order.id).create({})
        self.assertEqual(wizard.phone, '+44 7700 900123')
        wizard.message = 'Hello'
        self.assertEqual(wizard.action_send()['url'], 'https://wa.me/447700900123?text=Hello')
        wizard.phone = 'none'
        with self.assertRaises(UserError):
            wizard.action_send()
        with self.assertRaises(UserError):
            order.with_user(self.user).action_axs_whatsapp_direct()

    def test_followers(self):
        rep = self.env['res.users'].create({'name': 'AXS Rep', 'login': 'axs_rep_test', 'email': 'rep@example.com'})
        control = self.rfq([(self.p1, 1, 3.0)], user_id=rep.id)
        self.assertIn(rep.partner_id, control.message_partner_ids)
        control.with_context(mark_rfq_as_sent=True, mail_post_autofollow=True).message_post(
            body='RFQ', partner_ids=self.vendor.ids)
        self.assertIn(self.vendor, control.message_partner_ids)
        self.set_company(axs_po_no_follow_user=True, axs_po_no_follow_vendor_send=True,
                         axs_po_no_follow_vendor_confirm=True)
        order = self.rfq([(self.p1, 1, 3.0)], user_id=rep.id)
        self.assertNotIn(rep.partner_id, order.message_partner_ids)
        order.with_context(mark_rfq_as_sent=True, mail_post_autofollow=True).message_post(
            body='RFQ', partner_ids=self.vendor.ids)
        self.assertNotIn(self.vendor, order.message_partner_ids)
        order.button_confirm()
        self.assertNotIn(self.vendor, order.message_partner_ids)
        if MAJOR <= 18:
            self.set_company(axs_po_no_follow_vendor_confirm=False)
            other = self.rfq([(self.p1, 1, 3.0)])
            other.button_confirm()
            self.assertIn(self.vendor, other.message_partner_ids)

    def test_documents(self):
        order = self.rfq([(self.p1, 1, 3.0)])
        today = fields.Date.context_today(order)
        doc = self.env['axs.purchase.document'].create({
            'name': 'Certificate', 'order_id': order.id, 'file': base64.b64encode(b'%PDF-1.4 test').decode(),
            'file_name': 'certificate.pdf', 'expiry_date': today + timedelta(days=3), 'notify': True,
            'notify_user_ids': [(6, 0, self.user.ids)], 'notify_vendor': True})
        self.assertEqual(doc.state, 'soon')
        self.assertEqual(order.axs_document_count, 1)
        self.assertIn('/web/content/axs.purchase.document/%s/file/certificate.pdf' % doc.id, doc.action_preview()['url'])
        mails = self.env['mail.mail'].search([])
        self.env['axs.purchase.document']._cron_notify_expiry()
        self.assertFalse(doc.notified_on, 'not due yet')
        self.set_company(axs_po_doc_notify_days=5)
        self.env['axs.purchase.document']._cron_notify_expiry()
        self.assertTrue(doc.notified_on)
        ours = [('model', '=', 'axs.purchase.document'), ('res_id', '=', doc.id)]
        new_mail = self.env['mail.mail'].search(ours) - mails
        self.assertEqual(len(new_mail), 1)
        self.assertEqual(new_mail.recipient_ids, self.user.partner_id | self.vendor)
        self.assertIn('Certificate', new_mail.subject)
        self.env['axs.purchase.document']._cron_notify_expiry()
        self.assertEqual(len(self.env['mail.mail'].search(ours) - mails), 1, 'sent once')
        expired = self.env['axs.purchase.document'].create({'name': 'Old', 'order_id': order.id,
                                                           'expiry_date': today - timedelta(days=1)})
        self.assertEqual(expired.state, 'expired')
        with self.assertRaises(UserError):
            expired.action_preview()

    # ------------------------------------------------------------------ reports, signature, discount

    def test_reports(self):
        rfq_only = self.env['axs.purchase.report.template'].create({
            'name': 'Terms for Quotes', 'auto_add': True, 'print_on': 'rfq', 'border': True,
            'section_ids': [(0, 0, {'title': 'Validity', 'content_type': 'text',
                                    'content_text': 'Quotes are valid 30 days.'})]})
        po_only = self.env['axs.purchase.report.template'].create({
            'name': 'Delivery Terms', 'auto_add': True, 'print_on': 'po', 'layout': 'internal',
            'section_ids': [(0, 0, {'title': 'Delivery', 'content_type': 'html',
                                    'content_html': '<p>Deliver to <b>Gate 4</b>.</p>'})]})
        order = self.rfq([(self.p1, 10, 3.0)])
        self.assertEqual(order.axs_report_template_ids, rfq_only | po_only)
        self.assertEqual(order._axs_print_templates(), rfq_only)
        Report = self.env['ir.actions.report']
        html = str(Report._render_qweb_html('purchase.report_purchasequotation', order.ids)[0])
        self.assertIn('Quotes are valid 30 days.', html)
        self.assertNotIn('Gate 4', html)
        self.set_company(axs_po_signature=True)
        png = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')
        order.write({'axs_signature': png, 'axs_signed_by': 'Dana Buyer', 'axs_signed_on': fields.Date.today()})
        order.button_confirm()
        html = str(Report._render_qweb_html('purchase.report_purchaseorder', order.ids)[0])
        self.assertIn('Gate 4', html)
        self.assertNotIn('Quotes are valid 30 days.', html)
        self.assertIn('o_axs_signature', html)
        self.assertIn('Dana Buyer', html)
        standalone = str(Report._render_qweb_html('axs_purchase_tools.report_axs_template_document', po_only.ids)[0])
        self.assertIn('Gate 4', standalone)
        self.assertIn(self.company.name, standalone)
        receipt = str(Report._render_qweb_html('axs_purchase_tools.report_purchase_receipt_document', order.ids)[0])
        self.assertIn('o_axs_receipt', receipt)
        self.assertIn('Purchase Order', receipt)
        self.assertIn('AXS Steel Bolt', receipt)

    def test_discount(self):
        order = self.rfq([(self.p2, 10, 20.0)])
        order.order_line.discount = 25
        self.assertAlmostEqual(order.order_line.price_subtotal, 150.0)
        self.assertAlmostEqual(order.amount_untaxed, 150.0)
        order.button_confirm()
        order.action_create_invoice()
        bill_line = order.invoice_ids.invoice_line_ids.filtered(lambda l: l.product_id == self.p2)
        self.assertEqual(bill_line.discount, 25)
        self.assertAlmostEqual(bill_line.price_subtotal, 150.0)
        html = str(self.env['ir.actions.report']._render_qweb_html('purchase.report_purchaseorder', order.ids)[0])
        self.assertIn('Disc', html)

    # ------------------------------------------------------------------ settings and access

    def test_settings_groups(self):
        group = self.env.ref('axs_purchase_tools.group_axs_po_import')
        self.assertFalse(self.user.has_group('axs_purchase_tools.group_axs_po_import'))
        self.assertTrue(self.manager.has_group('axs_purchase_tools.group_axs_po_import'))
        settings = self.env['res.config.settings'].create({'axs_tool_import': True})
        settings.execute()
        self.env.invalidate_all()
        self.assertTrue(self.user.has_group('axs_purchase_tools.group_axs_po_import'))
        self.assertIn(group, self.env.ref('purchase.group_purchase_user').implied_ids)
        order = self.rfq([])
        action = order.with_user(self.user).action_axs_import_lines()
        self.assertEqual(action['res_model'], 'axs.purchase.import.wizard')


@tagged('post_install', '-at_install', 'axs_purchase_tools')
class TestPurchaseCustomFields(TestPurchaseToolsBase):
    """Custom fields change the registry, so they run in their own class."""

    def test_custom_fields(self):
        # the fields are added to the registry: make sure it is rebuilt after the test
        self.addCleanup(setattr, self.registry, 'registry_invalidated', True)
        tab = self.env['axs.purchase.custom.tab'].create({'name': 'extra_info', 'label': 'Extra Info'})
        phone = self.env['axs.purchase.custom.field'].create({
            'name': 'x_axs_site_phone', 'field_description': 'Site Phone', 'ttype': 'char', 'widget': 'phone',
            'anchor': 'partner_ref', 'tracking': True})
        level = self.env['axs.purchase.custom.field'].create({
            'name': 'x_axs_urgency', 'field_description': 'Urgency', 'ttype': 'selection', 'widget': 'radio',
            'selection_options': 'low:Low\nhigh:High', 'position': 'tab', 'tab_id': tab.id})
        with self.assertRaises(ValidationError):
            self.env['axs.purchase.custom.field'].create({'name': 'bad name', 'field_description': 'Bad'})
        with self.assertRaises(ValidationError):
            self.env['axs.purchase.custom.field'].create({
                'name': 'x_axs_bad', 'field_description': 'Bad', 'ttype': 'integer', 'widget': 'phone'})
        with self.assertRaises(UserError):
            phone.with_user(self.user).action_create_field()
        (phone | level).action_create_field()
        self.assertEqual(tab.state, 'done')
        self.assertIn('x_axs_site_phone', self.env['purchase.order']._fields)
        arch = self.env['purchase.order'].get_view(view_type='form')['arch']
        self.assertIn('x_axs_site_phone', arch)
        self.assertIn('axs_tab_extra_info', arch)
        self.assertIn('x_axs_urgency', arch)
        order = self.rfq([(self.p1, 1, 3.0)])
        order.write({'x_axs_site_phone': '+1 555 0100', 'x_axs_urgency': 'high'})
        self.assertEqual(order.x_axs_urgency, 'high')
        with self.assertRaises(UserError):
            phone.ttype = 'text'
        phone.field_description = 'Site Phone Number'
        self.assertEqual(phone.field_id.field_description, 'Site Phone Number')
        with self.assertRaises(UserError):
            tab.action_remove_tab()
        level.action_remove_field()
        tab.action_remove_tab()
        self.assertNotIn('x_axs_urgency', self.env['purchase.order']._fields)
        arch = self.env['purchase.order'].get_view(view_type='form')['arch']
        self.assertNotIn('axs_tab_extra_info', arch)
        phone.unlink()
        self.assertNotIn('x_axs_site_phone', self.env['purchase.order']._fields)

