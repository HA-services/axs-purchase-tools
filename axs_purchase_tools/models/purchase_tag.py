from random import randint

from odoo import fields, models


class AxsPurchaseTag(models.Model):
    _name = 'axs.purchase.tag'
    _description = 'Purchase Tag'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    color = fields.Integer(default=lambda self: randint(1, 11))
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', 'Company')

    _name_uniq = models.Constraint(
        'unique (name, company_id)',
        'A purchase tag with this name already exists.',
    )
