from odoo import api, fields, models

TOOL_GROUPS = [
    ('axs_tool_import', 'group_axs_po_import'),
    ('axs_tool_archive', 'group_axs_po_archive'),
    ('axs_tool_cancel', 'group_axs_po_cancel'),
    ('axs_tool_revision', 'group_axs_po_revision'),
    ('axs_tool_document', 'group_axs_po_document'),
    ('axs_tool_whatsapp', 'group_axs_po_whatsapp'),
    ('axs_tool_receipt', 'group_axs_po_receipt'),
    ('axs_tool_discount', 'group_axs_po_discount'),
]


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # Tool groups given to every purchase user. Plain booleans rather than implied_group settings: Odoo 20
    # refuses to delete groups linked to settings fields, which would leave them behind at uninstall.
    axs_tool_import = fields.Boolean('Import Purchase Orders')
    axs_tool_archive = fields.Boolean('Archive Purchase Orders')
    axs_tool_cancel = fields.Boolean('Advanced Cancel')
    axs_tool_revision = fields.Boolean('Purchase Revisions')
    axs_tool_document = fields.Boolean('Purchase Documents')
    axs_tool_whatsapp = fields.Boolean('WhatsApp')
    axs_tool_receipt = fields.Boolean('Purchase Receipt Report')
    axs_tool_discount = fields.Boolean('Discount on Purchase Lines')

    axs_po_split_reduce_source = fields.Boolean(related='company_id.axs_po_split_reduce_source', readonly=False)
    axs_po_history_limit = fields.Integer(related='company_id.axs_po_history_limit', readonly=False)
    axs_po_price_history_limit = fields.Integer(related='company_id.axs_po_price_history_limit', readonly=False)
    axs_po_price_history_states = fields.Selection(related='company_id.axs_po_price_history_states', readonly=False)
    axs_po_no_follow_vendor_confirm = fields.Boolean(
        related='company_id.axs_po_no_follow_vendor_confirm', readonly=False)
    axs_po_no_follow_vendor_send = fields.Boolean(related='company_id.axs_po_no_follow_vendor_send', readonly=False)
    axs_po_no_follow_user = fields.Boolean(related='company_id.axs_po_no_follow_user', readonly=False)
    axs_po_revision_chatter = fields.Boolean(related='company_id.axs_po_revision_chatter', readonly=False)
    axs_po_signature = fields.Boolean(related='company_id.axs_po_signature', readonly=False)
    axs_po_doc_notify_days = fields.Integer(related='company_id.axs_po_doc_notify_days', readonly=False)
    axs_po_search_field_ids = fields.Many2many(related='company_id.axs_po_search_field_ids', readonly=False)
    axs_po_whatsapp_report_url = fields.Boolean(related='company_id.axs_po_whatsapp_report_url', readonly=False)

    @api.model
    def get_values(self):
        res = super().get_values()
        users = self.env.ref('purchase.group_purchase_user')
        for field, xmlid in TOOL_GROUPS:
            res[field] = self.env.ref('axs_purchase_tools.%s' % xmlid) in users.implied_ids
        return res

    def set_values(self):
        super().set_values()
        users = self.env.ref('purchase.group_purchase_user').sudo()
        for field, xmlid in TOOL_GROUPS:
            group = self.env.ref('axs_purchase_tools.%s' % xmlid).sudo()
            given = group in users.implied_ids
            if self[field] and not given:
                users._apply_group(group)
            elif not self[field] and given:
                users._remove_group(group)
