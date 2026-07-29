# -*- coding: utf-8 -*-
from odoo.tests import common
from odoo.exceptions import UserError

class TestEslMrpTracking(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super(TestEslMrpTracking, cls).setUpClass()
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.stock_location = cls.warehouse.lot_stock_id
        cls.production_location = cls.env.ref('stock.location_operators') or cls.warehouse.company_id.internal_transit_location_id

        # Find existing Customer
        cls.customer = cls.env['res.partner'].search([], limit=1)

        # Create Cylinder Product
        cls.cylinder_product = cls.env['product.product'].create({
            'name': 'Test Cylinder',
            'type': 'consu',
            'is_cylinder': True,
        })

        # Create Normal Product for MO
        cls.finished_product = cls.env['product.product'].create({
            'name': 'Finished Product',
            'type': 'consu',
        })

    def test_cylinder_flow(self):
        """ Test that the Cylinder stock moves are created and validated correctly
            during the Manufacturing Order lifecycle.
        """
        # Create Manufacturing Order with Cylinder
        mo = self.env['mrp.production'].create({
            'product_id': self.finished_product.id,
            'product_qty': 1.0,
            'cylinder_id': self.cylinder_product.id,
            'location_src_id': self.stock_location.id,
            'location_dest_id': self.stock_location.id,
        })
        self.assertEqual(mo.state, 'draft')

        # No cylinder moves should be created in draft state
        draft_moves = self.env['stock.move'].search([
            ('is_cylinder_move', '=', True),
            ('raw_material_production_id', '=', mo.id),
        ])
        self.assertFalse(draft_moves)

        # Confirm the MO
        mo.action_confirm()
        self.assertEqual(mo.state, 'confirmed')

        # Verify that a done stock move from stock to production was created for the cylinder
        issue_moves = self.env['stock.move'].search([
            ('is_cylinder_move', '=', True),
            ('raw_material_production_id', '=', mo.id),
            ('product_id', '=', self.cylinder_product.id),
            ('location_id', '=', self.stock_location.id),
            ('location_dest_id', '=', mo.production_location_id.id),
        ])
        self.assertEqual(len(issue_moves), 1)
        self.assertEqual(issue_moves.state, 'done')
        self.assertEqual(issue_moves.quantity, 1.0)

        # Mark MO as Done (Produce All)
        mo.button_mark_done()
        self.assertEqual(mo.state, 'done')

        # Verify that a done stock move from production back to stock was created for the cylinder
        return_moves = self.env['stock.move'].search([
            ('is_cylinder_move', '=', True),
            ('origin', '=', mo.name),
            ('raw_material_production_id', '=', mo.id),
            ('product_id', '=', self.cylinder_product.id),
            ('location_id', '=', mo.production_location_id.id),
            ('location_dest_id', '=', self.stock_location.id),
        ])
        self.assertEqual(len(return_moves), 1)
        self.assertEqual(return_moves.state, 'done')
        self.assertEqual(return_moves.quantity, 1.0)

    def test_mrp_tracking_picking_partner_id(self):
        """ Test that picking_partner_id on stock.move.lines is correctly computed
            from the Manufacturing Order partner when there is no picking.
        """
        # Create Manufacturing Order with Partner and Cylinder
        mo = self.env['mrp.production'].create({
            'product_id': self.finished_product.id,
            'product_qty': 1.0,
            'partner_id': self.customer.id,
            'cylinder_id': self.cylinder_product.id,
            'location_src_id': self.stock_location.id,
            'location_dest_id': self.stock_location.id,
        })
        mo.action_confirm()

        # Retrieve the move line for cylinder issue
        cylinder_move = self.env['stock.move'].search([
            ('is_cylinder_move', '=', True),
            ('raw_material_production_id', '=', mo.id),
            ('product_id', '=', self.cylinder_product.id),
        ], limit=1)
        self.assertTrue(cylinder_move)

        # Retrieve the move line
        move_line = cylinder_move.move_line_ids
        self.assertTrue(move_line)
        self.assertEqual(move_line.picking_partner_id, self.customer)
