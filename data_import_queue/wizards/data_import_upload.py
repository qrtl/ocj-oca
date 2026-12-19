# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

import base64

from odoo import fields, models
from odoo.exceptions import UserError


class DataImportUpload(models.TransientModel):
    _name = "data.import.upload"
    _description = "Import a File"

    type_id = fields.Many2one("data.import.type", string="Import Type", required=True)
    file = fields.Binary(required=True)
    file_name = fields.Char()

    def action_import(self):
        """Log the uploaded file and schedule its import."""
        self.ensure_one()
        log = self.type_id._take_in(self.file_name, base64.b64decode(self.file))
        if not log:
            raise UserError(
                self.env._(
                    "%(file)s was imported in full already.", file=self.file_name
                )
            )
        # Imported as a file taken in by a scheduled action is: the user
        # needs no access to what the file changes.
        log.sudo()._enqueue_parse()
        return {
            "type": "ir.actions.act_window",
            "res_model": "data.import.log",
            "res_id": log.id,
            "view_mode": "form",
        }
