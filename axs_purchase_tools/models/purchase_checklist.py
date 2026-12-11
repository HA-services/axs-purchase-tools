from odoo import api, fields, models

CHECK_STATES = [('new', 'To Do'), ('done', 'Completed'), ('cancel', 'Cancelled')]


class AxsPurchaseChecklist(models.Model):
    _name = 'axs.purchase.checklist'
    _description = 'Purchase Checklist Item'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    description = fields.Text()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', 'Company')


class AxsPurchaseChecklistTemplate(models.Model):
    _name = 'axs.purchase.checklist.template'
    _description = 'Purchase Checklist Template'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    is_default = fields.Boolean(
        'Add to New Orders', help='Its checklist items are added to every new request for quotation.')
    checklist_ids = fields.Many2many(
        'axs.purchase.checklist', 'axs_purchase_checklist_template_rel', 'template_id', 'checklist_id',
        string='Checklist Items')
    company_id = fields.Many2one('res.company', 'Company')


class AxsPurchaseChecklistLine(models.Model):
    _name = 'axs.purchase.checklist.line'
    _description = 'Purchase Order Checklist'
    _order = 'sequence, id'

    order_id = fields.Many2one('purchase.order', required=True, ondelete='cascade', index=True)
    checklist_id = fields.Many2one('axs.purchase.checklist', 'Item', required=True, ondelete='restrict')
    sequence = fields.Integer(default=10)
    description = fields.Text()
    state = fields.Selection(CHECK_STATES, default='new', required=True)
    done_by_id = fields.Many2one('res.users', 'Done By', readonly=True)
    done_on = fields.Datetime('Done On', readonly=True)

    @api.onchange('checklist_id')
    def _onchange_checklist_id(self):
        if self.checklist_id and not self.description:
            self.description = self.checklist_id.description

    def action_done(self):
        self.write({'state': 'done', 'done_by_id': self.env.user.id, 'done_on': fields.Datetime.now()})

    def action_cancel(self):
        self.write({'state': 'cancel', 'done_by_id': False, 'done_on': False})

    def action_reset(self):
        self.write({'state': 'new', 'done_by_id': False, 'done_on': False})
