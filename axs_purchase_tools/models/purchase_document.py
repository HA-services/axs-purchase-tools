from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AxsPurchaseDocument(models.Model):
    _name = 'axs.purchase.document'
    _description = 'Purchase Document'
    _inherit = ['mail.thread']
    _order = 'expiry_date, id desc'

    name = fields.Char(required=True, tracking=True)
    order_id = fields.Many2one('purchase.order', 'Purchase Order', required=True, ondelete='cascade', index=True)
    partner_id = fields.Many2one(related='order_id.partner_id', string='Vendor', store=True)
    company_id = fields.Many2one(related='order_id.company_id', store=True)
    file = fields.Binary('File', attachment=True)
    file_name = fields.Char('File Name')
    expiry_date = fields.Date('Expiry Date', tracking=True)
    notify = fields.Boolean('Notify on Expiry', tracking=True,
                            help='Send an email when the document reaches its expiry date.')
    notify_user_ids = fields.Many2many(
        'res.users', 'axs_purchase_document_user_rel', 'document_id', 'user_id', string='Notify Users',
        domain=[('share', '=', False)])
    notify_vendor = fields.Boolean('Notify Vendor')
    notified_on = fields.Datetime('Notified On', readonly=True, copy=False)
    note = fields.Text()
    state = fields.Selection(
        [('none', 'No Expiry'), ('valid', 'Valid'), ('soon', 'Expiring Soon'), ('expired', 'Expired')],
        compute='_compute_state', string='Status')
    color = fields.Integer(compute='_compute_state')

    @api.depends('expiry_date')
    def _compute_state(self):
        today = fields.Date.context_today(self)
        for doc in self:
            if not doc.expiry_date:
                doc.state, doc.color = 'none', 0
            elif doc.expiry_date < today:
                doc.state, doc.color = 'expired', 1
            elif doc.expiry_date <= today + timedelta(days=max(doc.company_id.axs_po_doc_notify_days, 7)):
                doc.state, doc.color = 'soon', 2
            else:
                doc.state, doc.color = 'valid', 10

    def _axs_recipient_partners(self):
        self.ensure_one()
        partners = self.notify_user_ids.partner_id
        if self.notify_vendor and self.order_id.partner_id:
            partners |= self.order_id.partner_id
        return partners.filtered('email')

    def action_preview(self):
        self.ensure_one()
        if not self.file:
            raise UserError(_('This document has no file.'))
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/axs.purchase.document/%s/file/%s?download=false' % (
                self.id, self.file_name or 'document'),
            'target': 'new',
        }

    def action_send_notification(self):
        template = self.env.ref('axs_purchase_tools.mail_template_document_expiry')
        for doc in self:
            partners = doc._axs_recipient_partners()
            if not partners:
                raise UserError(_('Add users to notify, or tick Notify Vendor with a vendor that has an email.'))
            template.send_mail(doc.id, force_send=False, email_values={'recipient_ids': [(6, 0, partners.ids)]})
            doc.order_id.message_post(body=_('Expiry notice sent for document %s to %s.') % (
                doc.name, ', '.join(partners.mapped('name'))))
            doc.notified_on = fields.Datetime.now()
        return True

    @api.model
    def _cron_notify_expiry(self):
        today = fields.Date.context_today(self)
        docs = self.search([('notify', '=', True), ('notified_on', '=', False), ('expiry_date', '!=', False)])
        due = docs.filtered(lambda d: d.expiry_date - timedelta(days=d.company_id.axs_po_doc_notify_days) <= today)
        for doc in due:
            if doc._axs_recipient_partners():
                doc.action_send_notification()
        return True

    @api.onchange('file_name')
    def _onchange_file_name(self):
        if self.file_name and not self.name:
            self.name = self.file_name
