# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

import base64

from odoo import fields, models
from odoo.exceptions import UserError


class DataImportUpload(models.TransientModel):
    _name = "data.import.upload"
    _description = "Import a File"

    profile_id = fields.Many2one(
        "data.import.profile", string="Import Profile", required=True
    )
    file = fields.Binary(required=True)
    file_name = fields.Char()

    def action_import(self):
        """Log the uploaded file and schedule its import."""
        self.ensure_one()
        # Taken in and imported as a file from a scheduled action is: the user
        # creates no log directly, and needs no access to what the file changes.
        profile = self.profile_id.sudo()
        log = profile._take_in(self.file_name, base64.b64decode(self.file))
        if not log:
            raise UserError(
                self.env._(
                    "%(file)s was imported in full already.", file=self.file_name
                )
            )
        log._enqueue_parse()
        return {
            "type": "ir.actions.act_window",
            "res_model": "data.import.log",
            "res_id": log.id,
            "view_mode": "form",
        }
