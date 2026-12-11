from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    axs_whatsapp_signature = fields.Text(
        'WhatsApp Signature', help='Added at the end of WhatsApp messages sent from purchase orders.')

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ['axs_whatsapp_signature']

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ['axs_whatsapp_signature']
