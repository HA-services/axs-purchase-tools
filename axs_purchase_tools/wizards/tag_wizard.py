from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AxsPurchaseTagWizard(models.TransientModel):
    _name = 'axs.purchase.tag.wizard'
    _description = 'Update Purchase Tags'

    order_ids = fields.Many2many('purchase.order', 'axs_purchase_tag_wizard_order_rel', 'wizard_id', 'order_id',
                                 string='Orders')
    mode = fields.Selection([('add', 'Add the tags'), ('replace', 'Replace all tags'), ('remove', 'Remove the tags')],
                            required=True, default='add')
    tag_ids = fields.Many2many('axs.purchase.tag', 'axs_purchase_tag_wizard_tag_rel', 'wizard_id', 'tag_id',
                               string='Tags')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if self.env.context.get('active_model') == 'purchase.order' and 'order_ids' in fields_list:
            res['order_ids'] = [(6, 0, self.env.context.get('active_ids', []))]
        return res

    def action_apply(self):
        self.ensure_one()
        if not self.order_ids:
            raise UserError(_('Select at least one order.'))
        if self.mode == 'replace':
            self.order_ids.write({'axs_tag_ids': [(6, 0, self.tag_ids.ids)]})
        elif self.mode == 'add':
            self.order_ids.write({'axs_tag_ids': [(4, tag.id) for tag in self.tag_ids]})
        else:
            self.order_ids.write({'axs_tag_ids': [(3, tag.id) for tag in self.tag_ids]})
        return {'type': 'ir.actions.act_window_close'}
