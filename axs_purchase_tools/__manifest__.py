{
    'name': 'All-in-One Purchase Tools Pro',
    'version': '16.0.1.0.0',
    'summary': 'Split, extract and merge RFQs, cancel with bills, revisions, checklists, documents with expiry '
               'reminders, templates, tags, imports, Excel, reorder and price history, custom fields, WhatsApp, '
               'signatures and more for purchases',
    'description': 'Purchase productivity tools by AXSync.',
    'category': 'Inventory/Purchase',
    'author': 'AXSync',
    'website': 'https://axsync.com',
    'support': 'hunain@axsync.com',
    'license': 'OPL-1',
    'price': 40.0,
    'currency': 'USD',
    'depends': ['purchase_stock'],
    'external_dependencies': {'python': ['xlsxwriter', 'openpyxl', 'xlrd']},
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/purchase_tools_data.xml',
        'views/purchase_order_views.xml',
        'views/discount_views.xml',
        'views/config_views.xml',
        'views/wizard_views.xml',
        'views/settings_views.xml',
        'views/product_views.xml',
        'views/res_users_views.xml',
        'report/report_templates.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'axs_purchase_tools/static/src/scss/purchase_tools.scss',
        ],
    },
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': False,
}
