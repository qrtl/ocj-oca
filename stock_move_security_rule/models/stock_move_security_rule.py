# Copyright 2026 Quartile (https://www.quartile.co)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import ast

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain


class StockMoveSecurityRule(models.Model):
    _name = "stock.move.security.rule"
    _description = "Stock Move Security Rule"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one("res.company")
    location_ids = fields.Many2many(
        "stock.location",
        "stock_move_security_rule_location_rel",
        "rule_id",
        "location_id",
        string="Source Locations",
        help="The rule applies to move lines taken from one of these locations "
        "or from a location under one of them. Leave empty for any location.",
    )
    location_dest_ids = fields.Many2many(
        "stock.location",
        "stock_move_security_rule_location_dest_rel",
        "rule_id",
        "location_id",
        string="Destination Locations",
        help="The rule applies to move lines sent to one of these locations "
        "or to a location under one of them. Leave empty for any location.",
    )
    domain = fields.Char(
        default="[]",
        required=True,
        help="Further condition on the move lines the rule applies to.",
    )
    group_ids = fields.Many2many(
        "res.groups",
        string="Allowed Groups",
        required=True,
        help="Only users in one of these groups can complete the move lines "
        "the rule applies to.",
    )

    @api.constrains("domain")
    def _check_domain(self):
        for rule in self:
            try:
                Domain(ast.literal_eval(rule.domain)).validate(
                    self.env["stock.move.line"]
                )
            except Exception as e:
                raise ValidationError(
                    self.env._(
                        "The domain of the rule %(rule)s is not valid: %(error)s",
                        rule=rule.display_name,
                        error=e,
                    )
                ) from e

    def _filter_move_lines(self, lines):
        """Return the move lines among ``lines`` that the rule applies to."""
        # An archived location must not empty the field: empty means any location.
        self = self.with_context(active_test=False)
        self.ensure_one()

        def under(location, locations):
            return not locations or any(
                location.parent_path.startswith(parent.parent_path)
                for parent in locations
            )

        lines = lines.filtered(
            lambda line: (not self.company_id or line.company_id == self.company_id)
            and under(line.location_id, self.location_ids)
            and under(line.location_dest_id, self.location_dest_ids)
        )
        return lines.filtered_domain(ast.literal_eval(self.domain))
