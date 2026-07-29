# -*- coding: utf-8 -*-
from odoo import api, fields, models

class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    picking_partner_id = fields.Many2one(
        'res.partner',
        string='Contact',
        compute='_compute_picking_partner_id',
        related=False,
        store=True,
        readonly=True
    )

    @api.depends(
        'picking_id.partner_id',
        'move_id.raw_material_production_id.partner_id',
        'move_id.production_id.partner_id',
        'move_id.restrict_partner_id'
    )
    def _compute_picking_partner_id(self):
        for line in self:
            if line.picking_id:
                line.picking_partner_id = line.picking_id.partner_id
            else:
                mo = line.move_id.raw_material_production_id or line.move_id.production_id
                if mo:
                    line.picking_partner_id = mo.partner_id or line.move_id.restrict_partner_id or False
                else:
                    line.picking_partner_id = line.move_id.restrict_partner_id or False
