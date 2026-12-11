from odoo import fields, models

PRICE_HISTORY_STATES = [
    ('both', 'Confirmed and locked orders'),
    ('purchase', 'Confirmed orders only'),
    ('done', 'Locked orders only'),
]


class ResCompany(models.Model):
    _inherit = 'res.company'

    axs_po_split_reduce_source = fields.Boolean(
        'Remove Split Quantity from the Source', default=True,
        help='When an order is split, the quantity moved to the other RFQ is removed from the original order.')
    axs_po_history_limit = fields.Integer('Orders in Reorder History', default=5)
    axs_po_price_history_limit = fields.Integer('Lines in Price History', default=10)
    axs_po_price_history_states = fields.Selection(PRICE_HISTORY_STATES, 'Price History From', default='both')
    axs_po_no_follow_vendor_confirm = fields.Boolean('Do Not Follow Vendor on Confirmation')
    axs_po_no_follow_vendor_send = fields.Boolean('Do Not Follow Vendor on Email')
    axs_po_no_follow_user = fields.Boolean('Do Not Follow Purchase Representative')
    axs_po_revision_chatter = fields.Boolean('Copy Chatter to Revisions')
    axs_po_signature = fields.Boolean('Purchase Order Signature')
    axs_po_doc_notify_days = fields.Integer(
        'Notify Days Before Expiry', default=0,
        help='Expiry notifications are sent this many days before the expiry date (0 sends them on the date).')
    axs_po_search_field_ids = fields.Many2many(
        'ir.model.fields', 'axs_company_po_search_field_rel', 'company_id', 'field_id',
        string='Product Search Fields',
        domain="[('model', '=', 'product.template'), ('store', '=', True), "
               "('ttype', 'in', ('char', 'text', 'selection', 'many2one', 'float', 'integer', 'monetary', 'boolean'))]")
    axs_po_whatsapp_report_url = fields.Boolean('Send Report Link in WhatsApp Messages')
