from odoo import _, api, fields, models


class AxsPurchaseWhatsappWizard(models.TransientModel):
    _name = 'axs.purchase.whatsapp.wizard'
    _description = 'Send by WhatsApp'

    order_id = fields.Many2one('purchase.order', readonly=True)
    partner_id = fields.Many2one('res.partner', 'Contact')
    phone = fields.Char('WhatsApp Number', help='With the country code, for example +44 7700 900123.')
    message = fields.Text(required=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        order = self.env['purchase.order'].browse(res.get('order_id') or self.env.context.get('default_order_id'))
        if order:
            res.setdefault('partner_id', order.partner_id.id)
            res.setdefault('phone', order._axs_whatsapp_number())
            res.setdefault('message', order._axs_whatsapp_message())
        elif 'message' in fields_list and self.env.user.axs_whatsapp_signature:
            res.setdefault('message', '\n\n' + self.env.user.axs_whatsapp_signature)
        return res

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        if self.partner_id:
            partner = self.partner_id
            self.phone = (partner.mobile if 'mobile' in partner._fields else False) or partner.phone or self.phone

    def action_send(self):
        self.ensure_one()
        self.env['purchase.order']._axs_check_group('axs_purchase_tools.group_axs_po_whatsapp', _('WhatsApp'))
        url = self.env['purchase.order']._axs_whatsapp_url(self.phone, self.message)
        if self.order_id:
            self.order_id._axs_log_whatsapp(self.phone, self.message)
        return {'type': 'ir.actions.act_url', 'url': url, 'target': 'new'}
