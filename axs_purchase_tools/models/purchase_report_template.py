from odoo import api, fields, models


class AxsPurchaseReportTemplate(models.Model):
    _name = 'axs.purchase.report.template'
    _description = 'Purchase Report Template'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', 'Company', default=lambda self: self.env.company)
    layout = fields.Selection(
        [('basic', 'Basic (no company details)'), ('internal', 'Internal (company name)'),
         ('full', 'Full (company name and address)')], default='full', required=True,
        help='Header used when the template is printed on its own.')
    border = fields.Boolean('Page Border', help='Draw a border around each section.')
    print_on = fields.Selection(
        [('both', 'Requests for quotation and purchase orders'), ('rfq', 'Requests for quotation only'),
         ('po', 'Purchase orders only')], 'Print On', default='both', required=True)
    auto_add = fields.Boolean('Add to New Orders', help='Selected by default on new requests for quotation.')
    section_ids = fields.One2many('axs.purchase.report.section', 'template_id', 'Sections', copy=True)


class AxsPurchaseReportSection(models.Model):
    _name = 'axs.purchase.report.section'
    _description = 'Purchase Report Template Section'
    _order = 'sequence, id'

    template_id = fields.Many2one('axs.purchase.report.template', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    title = fields.Char(translate=True)
    content_type = fields.Selection([('text', 'Text'), ('html', 'Formatted')], default='html', required=True)
    content_text = fields.Text('Text', translate=True)
    content_html = fields.Html('Content', translate=True, sanitize=True)

    @api.onchange('content_type')
    def _onchange_content_type(self):
        if self.content_type == 'html' and self.content_text and not self.content_html:
            self.content_html = self.content_text
