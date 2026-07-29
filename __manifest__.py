# -*- coding: utf-8 -*-

{
    "name": "ESL MRP Tracking",
    "version": "19.0.1.0.0",
    "summary": "Customer Tracking in Bills of Materials and Manufacturing Orders",
    "description": """
ESL MRP Tracking

This module extends the Manufacturing application by introducing
customer tracking throughout the manufacturing process.

Key Features:
- Add Customer field on Bills of Materials (BoM).
- Automatically propagate Customer from BoM to Manufacturing Orders.
- Assign the Customer as the Owner on related stock transfers.
- Improve traceability of customer-specific manufacturing operations.
""",
    "category": "Manufacturing",
    "author": "Ebitda Solutions LLP",
    "website": "https://www.ebitdasolutions.com",
    "license": "LGPL-3",

    "depends": [
        "mrp",
        "sale_mrp",
        "stock",
    ],

    "data": [
        "views/mrp_bom_views.xml",
        "views/mrp_production_views.xml",
        "views/product_views.xml",
        # "views/res_partner_views.xml",
    ],

    "installable": True,
    "application": False,
    "auto_install": False,
}