# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from contextlib import contextmanager

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user


class TestStockMoveSecurityRule(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.group = cls.env["res.groups"].create({"name": "Loss Transfers"})
        cls.other_group = cls.env["res.groups"].create({"name": "Other"})
        cls.user = new_test_user(
            cls.env, login="rule_user", groups="stock.group_stock_user"
        )
        cls.allowed_user = new_test_user(
            cls.env, login="rule_allowed_user", groups="stock.group_stock_user"
        )
        cls.allowed_user.group_ids = [Command.link(cls.group.id)]
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)], limit=1
        )
        cls.stock = cls.warehouse.lot_stock_id
        cls.shelf, cls.other_shelf = cls.env["stock.location"].create(
            [
                {"name": name, "usage": "internal", "location_id": cls.stock.id}
                for name in ("Shelf", "Other Shelf")
            ]
        )
        cls.loss = cls.env["stock.location"].create(
            {"name": "Loss", "usage": "inventory"}
        )
        cls.loss_bin = cls.env["stock.location"].create(
            {"name": "Bin", "usage": "inventory", "location_id": cls.loss.id}
        )
        cls.product, cls.other_product = cls.env["product.product"].create(
            [
                {"name": name, "is_storable": True}
                for name in ("Product", "Other Product")
            ]
        )
        for product in (cls.product, cls.other_product):
            cls.env["stock.quant"]._update_available_quantity(product, cls.shelf, 100)
        cls.rule = cls.env["stock.move.security.rule"].create(
            {
                "name": "Loss transfers",
                "location_ids": [Command.link(cls.stock.id)],
                "location_dest_ids": [Command.link(cls.loss.id)],
                "group_ids": [Command.link(cls.group.id)],
            }
        )

    def _transfer(self, location, location_dest, product=None, picking_type=None):
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": (picking_type or self.warehouse.int_type_id).id,
                "location_id": location.id,
                "location_dest_id": location_dest.id,
                "move_ids": [
                    Command.create(
                        {
                            "product_id": (product or self.product).id,
                            "product_uom_qty": 1,
                            "location_id": location.id,
                            "location_dest_id": location_dest.id,
                        }
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.move_ids.write({"quantity": 1, "picked": True})
        return picking

    def _validate(self, picking, user):
        picking.with_user(user).button_validate()
        self.assertEqual(picking.state, "done")

    @contextmanager
    def _blocked(self, rule_name="Loss transfers"):
        # The savepoint undoes the operation: the check comes after it is made.
        with self.assertRaisesRegex(UserError, rule_name), self.env.cr.savepoint():
            yield

    def _validate_blocked(self, picking):
        with self._blocked():
            picking.with_user(self.user).button_validate()

    def test_completion(self):
        # Child locations match, on both sides; the reverse direction does not.
        self._validate_blocked(self._transfer(self.shelf, self.loss_bin))
        self._validate(self._transfer(self.shelf, self.loss_bin), self.allowed_user)
        self._validate(self._transfer(self.shelf, self.other_shelf), self.user)
        self._validate(self._transfer(self.loss_bin, self.shelf), self.user)
        picking = self._transfer(self.shelf, self.loss_bin)
        picking.with_user(self.user).sudo().button_validate()
        self.assertEqual(picking.state, "done")
        # A rule left with archived locations only does not apply everywhere.
        self.rule.location_dest_ids = self.env["stock.location"].create(
            {"name": "Old Loss", "usage": "inventory", "active": False}
        )
        self._validate(self._transfer(self.shelf, self.other_shelf), self.user)
        self.rule.location_dest_ids = self.loss
        self.rule.company_id = self.env["res.company"].create({"name": "Other"})
        self._validate(self._transfer(self.shelf, self.loss_bin), self.user)
        self.rule.write({"company_id": False, "active": False})
        self._validate(self._transfer(self.shelf, self.loss_bin), self.user)

    def test_domain_and_several_rules(self):
        self.rule.domain = str([("product_id", "=", self.other_product.id)])
        self._validate(self._transfer(self.shelf, self.loss_bin), self.user)
        self._validate_blocked(
            self._transfer(self.shelf, self.loss_bin, self.other_product)
        )
        # Passing one of the matching rules is not enough.
        self.rule.copy(
            {"name": "Second", "group_ids": [Command.set(self.other_group.ids)]}
        )
        picking = self._transfer(self.shelf, self.loss_bin, self.other_product)
        with self._blocked("Second"):
            picking.with_user(self.allowed_user).button_validate()
        with self.assertRaises(ValidationError):
            self.rule.domain = "[("
        with self.assertRaises(ValidationError):
            self.rule.domain = "[('no_such_field', '=', 1)]"

    def test_inventory_adjustment(self):
        self.rule.write(
            {
                "location_ids": [Command.clear()],
                "location_dest_ids": [Command.clear()],
                "domain": "[('is_inventory', '=', True)]",
            }
        )
        quant = (
            self.env["stock.quant"]
            .with_user(self.user)
            .search(
                [
                    ("product_id", "=", self.product.id),
                    ("location_id", "=", self.shelf.id),
                ]
            )
        )
        # A count that changes nothing moves no stock, so no rule applies.
        quant.inventory_quantity = 100
        quant.action_apply_inventory()
        quant.inventory_quantity = 90
        with self._blocked():
            quant.action_apply_inventory()

    def test_lot_created_at_validation(self):
        # The lot only exists once core has completed the line.
        self.rule.write(
            {
                "location_ids": [Command.clear()],
                "location_dest_ids": [Command.clear()],
                "domain": "[('lot_id.name', '=like', 'R%')]",
            }
        )
        product = self.env["product.product"].create(
            {"name": "Tracked", "is_storable": True, "tracking": "lot"}
        )
        supplier = self.env["stock.location"].create(
            {"name": "Vendors", "usage": "supplier"}
        )
        picking = self._transfer(
            supplier, self.shelf, product, self.warehouse.in_type_id
        )
        picking.move_line_ids.lot_name = "R001"
        self._validate_blocked(picking)

    def test_done_line_edit(self):
        picking = self._transfer(self.shelf, self.loss_bin)
        self._validate(picking, self.allowed_user)
        line = picking.move_line_ids.with_user(self.user)
        line.write({"quantity": 1, "location_dest_id": self.loss_bin.id})
        with self._blocked():
            line.location_dest_id = self.other_shelf
        with self._blocked():
            line.quantity = 0
        with self._blocked():
            line.create(
                {
                    "picking_id": picking.id,
                    "product_id": self.product.id,
                    "quantity": 1,
                    "location_id": self.shelf.id,
                    "location_dest_id": self.loss_bin.id,
                }
            )
        picking = self._transfer(self.shelf, self.other_shelf)
        self._validate(picking, self.user)
        with self._blocked():
            picking.move_line_ids.with_user(self.user).location_dest_id = self.loss_bin
