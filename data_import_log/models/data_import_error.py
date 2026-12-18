# Copyright 2020-2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from odoo import fields, models


class DataImportError(models.Model):
    _name = "data.import.error"
    _description = "Data Import Error"

    row_no = fields.Integer("Row Number")
    unit_id = fields.Many2one("data.import.unit", index=True, ondelete="cascade")
    reference = fields.Char()
    error_message = fields.Text("Message")
    log_id = fields.Many2one("data.import.log", string="Log")
