# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.fields import Command

import logging

from odoo.http import request

_logger = logging.getLogger(__name__)

class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        compute='_compute_partner_id',
        store=True,
        readonly=False,
        help='Customer associated with this Manufacturing Order (MO).'
    )

    cylinder_id = fields.Many2one(
        'product.product',
        string='Cylinder',
        domain="[('is_cylinder', '=', True)]",
        compute='_compute_cylinder_id',
        store=True,
        required=True,
        readonly=False,
        help='Auto-populated from Sale Order cylinder line or partner cylinder. Can be changed manually.'
    )

    bom_id = fields.Many2one(
        'mrp.bom',
        domain="""[
            ('company_id', 'in', [company_id, False]),
            '|',
                ('product_id', '=', product_id),
                '&',
                    ('product_tmpl_id.product_variant_ids', '=', product_id),
                    ('product_id', '=', False),
            ('type', '=', 'normal'),
            ('partner_id', 'in', [partner_id, False])
        ]"""
    )

    move_raw_ids = fields.One2many(
        'stock.move',
        'raw_material_production_id',
        string='Components',
        domain=[('is_cylinder_move', '=', False)]
    )

    @api.depends(
        'sale_line_id',
        'sale_line_id.order_id',
        'sale_line_id.order_id.order_line',
        'origin',
        'partner_id'
    )
    @api.depends('partner_id')
    def _compute_cylinder_id(self):
        for production in self:
            production.cylinder_id = False

            # ---------------------------------------------------------------
            # NOTE: Cylinder has NO link with Sale Order. It is only related
            # to MRP (via partner/owner based stock quants, move lines, and
            # pickings). Sale Order based detection is intentionally disabled
            # below and kept commented for reference only.
            # ---------------------------------------------------------------

            # # 1. Get Sale Order
            # sale_order = production.sale_line_id.order_id if production.sale_line_id else False
            #
            # if not sale_order and production.origin:
            #     sale_order = self.env['sale.order'].search([
            #         ('name', '=', production.origin)
            #     ], limit=1)
            #
            # # 2. Check SO lines first
            # if sale_order:
            #     cylinder_line = sale_order.order_line.filtered(
            #         lambda l: l.product_id and l.product_id.is_cylinder
            #     )[:1]
            #
            #     if cylinder_line:
            #         production.cylinder_id = cylinder_line.product_id
            #         _logger.info(
            #             "Cylinder from SO line: %s",
            #             cylinder_line.product_id.display_name
            #         )
            #         continue

            # 3. Check inventory (quants) for this partner (owner)
            if production.partner_id:
                quant = self.env['stock.quant'].search([
                    ('owner_id', '=', production.partner_id.id),
                    ('product_id.is_cylinder', '=', True)
                ], limit=1)
                if quant:
                    production.cylinder_id = quant.product_id
                    _logger.info(
                        "Cylinder from stock quant for owner %s: %s",
                        production.partner_id.name,
                        quant.product_id.display_name
                    )
                    continue

                # 4. Check past done move lines for this partner (owner)
                move_line = self.env['stock.move.line'].search([
                    ('owner_id', '=', production.partner_id.id),
                    ('product_id.is_cylinder', '=', True),
                    ('state', '=', 'done')
                ], limit=1)
                if move_line:
                    production.cylinder_id = move_line.product_id
                    _logger.info(
                        "Cylinder from move lines for owner %s: %s",
                        production.partner_id.name,
                        move_line.product_id.display_name
                    )
                    continue

                # 5. Check pickings where owner is this partner
                picking = self.env['stock.picking'].search([
                    ('owner_id', '=', production.partner_id.id),
                    ('state', '!=', 'cancel')
                ], limit=1)
                if picking:
                    cylinder_move = picking.move_ids.filtered(lambda m: m.product_id and m.product_id.is_cylinder)[:1]
                    if cylinder_move:
                        production.cylinder_id = cylinder_move.product_id
                        _logger.info(
                            "Cylinder from picking owner %s: %s",
                            production.partner_id.name,
                            cylinder_move.product_id.display_name
                        )
                        continue

            # # 6. Fallback by picking origin matching SO name (SO based — removed)
            # if sale_order:
            #     picking = self.env['stock.picking'].search([
            #         ('origin', '=', sale_order.name),
            #         ('state', '!=', 'cancel')
            #     ], limit=1)
            #
            #     if picking:
            #         cylinder_move = picking.move_ids.filtered(lambda m: m.product_id and m.product_id.is_cylinder)[:1]
            #         if cylinder_move:
            #             production.cylinder_id = cylinder_move.product_id
            #             _logger.info(
            #                 "Cylinder from picking moves: %s",
            #                 production.cylinder_id.display_name
            #             )
            #             continue

            _logger.info("No cylinder found for MO: %s", production.name)


    @api.depends('sale_line_id', 'sale_line_id.order_id.partner_id', 'origin')
    def _compute_partner_id(self):
        for production in self:
            if production.sale_line_id:
                production.partner_id = production.sale_line_id.order_id.partner_id
            elif production.origin:
                # If created from procurement/replenishment where sale_line_id is not set
                sale_order = self.env['sale.order'].search([('name', '=', production.origin)], limit=1)
                if sale_order:
                    production.partner_id = sale_order.partner_id
                else:
                    if not production.partner_id:
                        production.partner_id = False
            else:
                if not production.partner_id:
                    production.partner_id = False

    @api.depends('bom_id', 'product_id', 'product_qty', 'product_uom_id', 'partner_id', 'sale_line_id', 'origin')
    def _compute_move_raw_ids(self):
        # We clean the custom moves (moves that have a sale_line_id or is_cylinder_move) before calling super
        # so standard Odoo doesn't touch or duplicate them.
        custom_moves_by_production = {}
        cylinder_moves_by_production = {}
        for production in self:
            custom_moves = production.move_raw_ids.filtered(lambda m: m.sale_line_id)
            cylinder_moves = production.move_raw_ids.filtered(lambda m: m.is_cylinder_move)

            unlink_commands = []
            if custom_moves:
                custom_moves_by_production[production.id] = custom_moves
                unlink_commands.extend([Command.unlink(m.id) for m in custom_moves])
            if cylinder_moves:
                cylinder_moves_by_production[production.id] = cylinder_moves
                unlink_commands.extend([Command.unlink(m.id) for m in cylinder_moves])

            if unlink_commands:
                production.move_raw_ids = unlink_commands

        # Call super to generate/update BOM moves
        super(MrpProduction, self)._compute_move_raw_ids()

        # Now restore, update, create, or delete the custom moves and cylinder moves
        for production in self:
            if production.state != 'draft' or self.env.context.get('skip_compute_move_raw_ids'):
                # If not draft, just link back the custom moves and cylinder moves we unlinked
                link_commands = []
                if production.id in custom_moves_by_production:
                    link_commands.extend([Command.link(m.id) for m in custom_moves_by_production[production.id]])
                if production.id in cylinder_moves_by_production:
                    link_commands.extend([Command.link(m.id) for m in cylinder_moves_by_production[production.id]])
                if link_commands:
                    production.move_raw_ids = link_commands
                continue

            list_commands = []

            # 1. Handle Custom Moves from Sale Order
            #
            # FIX (recursion bug): only treat a production as sale-order-driven
            # when it is DIRECTLY linked to a sale order line via sale_line_id
            # (this is how sale_mrp links the top-level MO created from an SO).
            #
            # The previous code also matched productions by searching for a
            # sale.order whose name equalled production.origin. That fallback
            # is unsafe: Odoo propagates the same origin string down an entire
            # procurement chain, so a child/component MO created to
            # manufacture a raw material for this MO would ALSO match the same
            # sale order. That child MO would then add a raw move for the
            # top-level finished product (or other unrelated SO lines) as one
            # of its own "components". If that product also has a
            # manufacture route, confirming it spawns another MO, which
            # matches the SO again, and so on - causing infinite recursion
            # between parent/child manufacturing orders (RecursionError).
            #
            # Restricting detection to sale_line_id (only true for the actual
            # top-level MO created from the SO, never for nested/component
            # MOs generated via procurement) eliminates the loop.
            sale_order = False
            if production.sale_line_id and production.sale_line_id.product_id == production.product_id:
                sale_order = production.sale_line_id.order_id

            # Get previously existing custom moves
            existing_custom_moves = custom_moves_by_production.get(production.id, self.env['stock.move'])
            # Also look if any custom moves are currently linked
            linked_custom_moves = production.move_raw_ids.filtered(lambda m: m.sale_line_id)
            all_existing_custom = existing_custom_moves | linked_custom_moves

            if not sale_order:
                # If no sale order, delete all custom moves
                if all_existing_custom:
                    list_commands.extend([Command.delete(m.id) for m in all_existing_custom])
            else:
                # Generate expected custom moves from SO lines
                expected_custom_vals = []
                for line in sale_order.order_line:
                    # Skip finished product to prevent loops
                    if line.product_id == production.product_id:
                        continue
                    # Skip non-product lines
                    if line.display_type or not line.product_id:
                        continue
                    # Only include consumable/storable products
                    if line.product_id.type != 'consu':
                        continue

                    raw_move_vals = production._get_move_raw_values(
                        line.product_id,
                        line.product_uom_qty,
                        line.product_uom_id,
                    )
                    raw_move_vals['sale_line_id'] = line.id
                    if production.partner_id:
                        raw_move_vals['restrict_partner_id'] = production.partner_id.id
                    expected_custom_vals.append(raw_move_vals)

                existing_custom_by_line = {m.sale_line_id.id: m for m in all_existing_custom}
                seen_line_ids = set()

                for vals in expected_custom_vals:
                    line_id = vals['sale_line_id']
                    seen_line_ids.add(line_id)
                    if line_id in existing_custom_by_line:
                        move = existing_custom_by_line[line_id]
                        # Update if quantity or product/uom changed
                        update_vals = {}
                        if move.product_uom_qty != vals['product_uom_qty']:
                            update_vals['product_uom_qty'] = vals['product_uom_qty']
                        if move.product_uom != vals['product_uom']:
                            update_vals['product_uom'] = vals['product_uom']
                        if production.partner_id and move.restrict_partner_id != production.partner_id:
                            update_vals['restrict_partner_id'] = production.partner_id.id
                        if update_vals:
                            list_commands.append(Command.update(move.id, update_vals))
                        else:
                            # Re-link the existing move if it was unlinked
                            if move not in production.move_raw_ids:
                                list_commands.append(Command.link(move.id))
                    else:
                        # Create new custom move
                        list_commands.append(Command.create(vals))

                # Delete custom moves that are no longer in the SO
                for line_id, move in existing_custom_by_line.items():
                    if line_id not in seen_line_ids:
                        list_commands.append(Command.delete(move.id))

            # 2. Handle Cylinder Move
            existing_cylinder_moves = cylinder_moves_by_production.get(production.id, self.env['stock.move'])
            linked_cylinder_moves = production.move_raw_ids.filtered(lambda m: m.is_cylinder_move)
            all_existing_cylinder = existing_cylinder_moves | linked_cylinder_moves

            # if production.cylinder_id:
            #     raw_move_vals = production._get_move_raw_values(
            #         production.cylinder_id,
            #         production.product_qty,
            #         production.cylinder_id.uom_id,
            #     )
            #     raw_move_vals['is_cylinder_move'] = True
            #     if production.partner_id:
            #         raw_move_vals['restrict_partner_id'] = production.partner_id.id
            #
            #     if all_existing_cylinder:
            #         # Update or recreate if cylinder product changed
            #         keep_move = all_existing_cylinder[0]
            #         for extra_move in all_existing_cylinder[1:]:
            #             list_commands.append(Command.delete(extra_move.id))
            #
            #         if keep_move.product_id != production.cylinder_id:
            #             # Recreate to avoid product_id write restrictions
            #             list_commands.append(Command.delete(keep_move.id))
            #             list_commands.append(Command.create(raw_move_vals))
            #         else:
            #             update_vals = {}
            #             if keep_move.product_uom_qty != production.product_qty:
            #                 update_vals['product_uom_qty'] = production.product_qty
            #             if production.partner_id and keep_move.restrict_partner_id != production.partner_id:
            #                 update_vals['restrict_partner_id'] = production.partner_id.id
            #             if update_vals:
            #                 list_commands.append(Command.update(keep_move.id, update_vals))
            #             else:
            #                 if keep_move not in production.move_raw_ids:
            #                     list_commands.append(Command.link(keep_move.id))
            #     else:
            #         # Create a new cylinder move
            #         list_commands.append(Command.create(raw_move_vals))
            # else:
            #     # Delete all cylinder moves
            #     if all_existing_cylinder:
            #         list_commands.extend([Command.delete(m.id) for m in all_existing_cylinder])

            if list_commands:
                production.move_raw_ids = list_commands

    def _validate_cylinder_move(self, product, from_location, to_location, production, description):
        """
        Create and immediately validate a cylinder stock move WITHOUT triggering
        Odoo's procurement engine (_action_confirm is intentionally skipped).
        Move lines are created directly to avoid spurious Production->Production moves.
        """
        move = self.env['stock.move'].sudo().create({
            'description_picking': description,
            'product_id': product.id,
            'product_uom_qty': 1.0,
            'product_uom': product.uom_id.id,
            'location_id': from_location.id,
            'location_dest_id': to_location.id,
            'is_cylinder_move': True,
            'raw_material_production_id': production.id,
            'origin': production.name,
            'state': 'confirmed',
            'restrict_partner_id': production.partner_id.id if production.partner_id else False,
        })
        # Create move line directly – bypasses procurement/push rules completely
        self.env['stock.move.line'].sudo().create({
            'move_id': move.id,
            'product_id': product.id,
            'product_uom_id': product.uom_id.id,
            'quantity': 1.0,
            'location_id': from_location.id,
            'location_dest_id': to_location.id,
            'picked': True,
        })
        move._action_done()
        return move

    def write(self, vals):
        cylinder_changes = {}
        if 'cylinder_id' in vals:
            for production in self:
                if production.state not in ('draft', 'done', 'cancel'):
                    cylinder_changes[production.id] = production.cylinder_id

        res = super(MrpProduction, self).write(vals)

        if 'partner_id' in vals:
            for production in self:
                if production.partner_id:
                    production.move_raw_ids.write({'restrict_partner_id': production.partner_id.id})
                    production.move_finished_ids.write({'restrict_partner_id': production.partner_id.id})
                    if production.picking_ids:
                        production.picking_ids.write({'owner_id': production.partner_id.id})

        if cylinder_changes:
            for production in self:
                old_cylinder = cylinder_changes.get(production.id)
                new_cylinder = production.cylinder_id
                if old_cylinder != new_cylinder:
                    # Return old cylinder if it was issued
                    if old_cylinder:
                        old_issue_move = self.env['stock.move'].search([
                            ('raw_material_production_id', '=', production.id),
                            ('product_id', '=', old_cylinder.id),
                            ('is_cylinder_move', '=', True),
                            ('location_id', '=', production.location_src_id.id),
                            ('location_dest_id', '=', production.production_location_id.id),
                            ('state', '=', 'done'),
                        ], limit=1)
                        if old_issue_move:
                            self._validate_cylinder_move(
                                old_cylinder,
                                production.production_location_id,
                                production.location_src_id,
                                production,
                                'Cylinder Return - Changed (%s)' % production.name,
                            )

                    # Issue new cylinder
                    if new_cylinder:
                        self._validate_cylinder_move(
                            new_cylinder,
                            production.location_src_id,
                            production.production_location_id,
                            production,
                            'Cylinder Issue - Changed (%s)' % production.name,
                        )
        return res

    def action_confirm(self):
        # ---------------------------------------------------------------
        # GUARD: detect circular manufacturing dependencies.
        #
        # Confirming an MO can trigger the procurement engine to create and
        # confirm further MOs for its own raw materials (if a component has
        # a "Manufacture" route). If a BOM/routing is misconfigured such
        # that a product ends up (directly or through a chain of
        # sub-assemblies) requiring itself to be manufactured, this call
        # chain never terminates: mo.action_confirm() keeps spawning new
        # MOs for the same product forever, and Python eventually dies with
        # an opaque "RecursionError: maximum recursion depth exceeded"
        # buried dozens of stack frames deep.
        #
        # We track the chain of product_ids currently being confirmed
        # (within this recursive call chain) via context. If we're asked to
        # confirm a product that's already in that chain, it's a cycle:
        # stop immediately with a clear error naming the product, instead
        # of letting Python's stack blow up.
        # ---------------------------------------------------------------
        chain = self.env.context.get('esl_mrp_confirm_chain', ())
        for production in self:
            if production.product_id.id in chain:
                raise UserError(_(
                    "Circular manufacturing dependency detected while confirming "
                    "Manufacturing Order %(mo)s for product '%(product)s'.\n\n"
                    "This product appears more than once in its own manufacturing "
                    "chain (its Bill of Materials, directly or through a "
                    "sub-assembly, ultimately requires manufacturing itself again). "
                    "Please review the BOM(s) and routes for '%(product)s' and "
                    "remove the circular reference before confirming this order."
                ) % {
                    'mo': production.name,
                    'product': production.product_id.display_name,
                })

        res = True
        for production in self:
            new_chain = chain + (production.product_id.id,)
            res = super(MrpProduction, production.with_context(
                esl_mrp_confirm_chain=new_chain
            )).action_confirm()
        return res

    def button_mark_done(self):
        res = super(MrpProduction, self).button_mark_done()
        for production in self:
            if production.cylinder_id and production.state == 'done':
                # Guard: only create once – must be Production->Stock direction
                existing_return = self.env['stock.move'].search([
                    ('raw_material_production_id', '=', production.id),
                    ('is_cylinder_move', '=', True),
                    ('location_id', '=', production.production_location_id.id),
                    ('location_dest_id', '=', production.location_src_id.id),
                    ('state', '=', 'done'),
                ], limit=1)
                if not existing_return:
                    self._validate_cylinder_move(
                        production.cylinder_id,
                        production.production_location_id,
                        production.location_src_id,
                        production,
                        'Cylinder Return (%s)' % production.name,
                    )
        return res

    def action_cancel(self):
        # Capture cylinder info before state change
        cylinder_info = {}
        for production in self:
            if production.cylinder_id and production.state not in ('done', 'cancel'):
                issue_done = self.env['stock.move'].search([
                    ('raw_material_production_id', '=', production.id),
                    ('is_cylinder_move', '=', True),
                    ('location_id', '=', production.location_src_id.id),
                    ('location_dest_id', '=', production.production_location_id.id),
                    ('state', '=', 'done'),
                ], limit=1)
                if issue_done:
                    cylinder_info[production.id] = production.cylinder_id

        res = super(MrpProduction, self).action_cancel()

        for production in self:
            cylinder = cylinder_info.get(production.id)
            if not cylinder:
                continue
            # Check if already returned
            already_returned = self.env['stock.move'].search([
                ('raw_material_production_id', '=', production.id),
                ('is_cylinder_move', '=', True),
                ('location_id', '=', production.production_location_id.id),
                ('location_dest_id', '=', production.location_src_id.id),
                ('state', '=', 'done'),
            ], limit=1)
            if not already_returned:
                self._validate_cylinder_move(
                    cylinder,
                    production.production_location_id,
                    production.location_src_id,
                    production,
                    'Cylinder Return - Cancelled (%s)' % production.name,
                )
        return res

    def _get_moves_raw_values(self):
        # We do not append custom moves here to prevent standard Odoo from duplicating
        # them inside _compute_move_raw_ids. Custom moves are added explicitly and managed
        # inside our override of _compute_move_raw_ids.
        return super(MrpProduction, self)._get_moves_raw_values()

    def _get_consumption_issues(self):
        res = super(MrpProduction, self)._get_consumption_issues()
        # Cylinder is handled separately (issue+return), suppress its consumption warning
        # Also suppress custom moves from Sale Order
        custom_products = self.move_raw_ids.filtered(lambda m: m.sale_line_id).mapped('product_id')
        filtered_res = [
            issue for issue in res
            if not (issue[0].cylinder_id and issue[1] == issue[0].cylinder_id)
            and issue[1] not in custom_products
        ]
        return filtered_res