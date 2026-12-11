from odoo import release

from . import res_company
from . import res_config_settings
from . import res_users
from . import purchase_tag
from . import purchase_template
from . import purchase_checklist
from . import purchase_document
from . import purchase_report_template
from . import purchase_custom_field
from . import purchase_order
from . import purchase_order_line
from . import product

if release.version_info[0] == 16:
    from . import purchase_discount
