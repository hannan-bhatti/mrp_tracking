# -*- coding: utf-8 -*-
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    cylinder_id = fields.Many2one(
        'product.product',
        string='Cylinder',
        domain="[('is_cylinder', '=', True)]",
        help='Default cylinder assigned to this contact/customer. '
             'Auto-populated on Manufacturing Orders when a Sale Order is created for this customer.',
    )
