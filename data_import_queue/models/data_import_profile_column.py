# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

import datetime
import re

from odoo import fields, models

MOMENT = re.compile(
    r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})"
    r"(?:[T ](\d{1,2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?)?$"
)


class DataImportProfileColumn(models.Model):
    _name = "data.import.profile.column"
    _description = "Data Import Profile Column"
    _order = "sequence, id"

    profile_id = fields.Many2one(
        "data.import.profile",
        string="Import Profile",
        required=True,
        index=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(
        required=True, help="Name the imports read the value of the column by."
    )
    label = fields.Char(
        "Header",
        help="Text of the header row that marks the column, for a file read by "
        "its header. Leave empty on every column to read the file by position.",
    )
    value_type = fields.Selection(
        [
            ("text", "Text"),
            ("integer", "Integer"),
            ("decimal", "Decimal"),
            ("date", "Date"),
            ("datetime", "Date and Time"),
        ],
        string="Type",
        required=True,
        default="text",
        help="A value that is not of this type rejects its unit. A date and "
        "time is handed over as the file gives it, with no time zone applied.",
    )
    required = fields.Boolean(help="A row without a value here rejects its unit.")

    def _moment(self, value):
        match = MOMENT.match(value)
        if not match:
            raise ValueError(value)
        return datetime.datetime(*(int(part or 0) for part in match.groups()))

    def _convert(self, value):
        """Return the value of a cell as its type; raise ``ValueError`` if not one."""
        self.ensure_one()
        if self.value_type == "text":
            return value
        if self.value_type == "integer":
            return int(value)
        if self.value_type == "decimal":
            return float(value)
        moment = self._moment(value)
        return moment if self.value_type == "datetime" else moment.date()
