# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

import base64

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class DataImportProfile(models.Model):
    _name = "data.import.profile"
    _description = "Data Import Profile"
    _order = "name"

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    code = fields.Selection(
        [],
        string="Import",
        help="What is done with the units of a file of this profile. The modules "
        "that know the data add their imports.",
    )
    file_format = fields.Selection(
        [("csv", "CSV"), ("xlsx", "Excel")], required=True, default="csv"
    )
    encoding = fields.Char(
        default="utf-8",
        help="Character encoding of the files. Ignored for Excel files.",
    )
    has_header = fields.Boolean(
        default=True,
        help="Whether the first row of a file holds the column names.",
    )
    column_ids = fields.One2many(
        "data.import.profile.column",
        "profile_id",
        string="Columns",
        copy=True,
        help="The columns of a file, in the order they appear in it. Leave "
        "empty to take every column as text under the name its header gives.",
    )
    unit_column = fields.Char(
        help="Name of the column, not its header, whose value tells which rows "
        "are imported together, such as a document number: rows sharing it "
        "are imported all or not at all. Leave empty to import every row on "
        "its own.",
    )
    log_ids = fields.One2many("data.import.log", "profile_id", string="Import Logs")

    @api.constrains("has_header", "column_ids")
    def _check_columns(self):
        for profile in self:
            labelled = profile.column_ids.filtered("label")
            if not profile.has_header and (labelled or not profile.column_ids):
                raise ValidationError(
                    self.env._(
                        "%(profile)s has no header row, so its columns are required, "
                        "and are read by position.",
                        profile=profile.name,
                    )
                )
            if labelled and labelled != profile.column_ids:
                raise ValidationError(
                    self.env._(
                        "Give a header to every column of %(profile)s, or to none.",
                        profile=profile.name,
                    )
                )

    def _take_in(self, name, content, **values):
        """Return the log created for a file of this profile.

        Empty when the same file was imported in full already: a sender
        resends a whole file to correct a unit of it, so an identical file is
        only refused once nothing of it is left to import.
        """
        self.ensure_one()
        log_model = self.env["data.import.log"]
        content_hash = log_model._content_hash(content)
        # Scoped by hand: files are taken in with elevated rights.
        values.setdefault("company_id", self.env.company.id)
        if log_model.search_count(
            [
                ("profile_id", "=", self.id),
                ("company_id", "=", values["company_id"]),
                ("file_name", "=", name),
                ("content_hash", "=", content_hash),
                ("state", "=", "done"),
            ],
            limit=1,
        ):
            return log_model
        attachment = self.env["ir.attachment"].create(
            {"name": name, "datas": base64.b64encode(content)}
        )
        return log_model.create(
            {
                "profile_id": self.id,
                "attachment_id": attachment.id,
                "content_hash": content_hash,
                "file_format": self.file_format,
                "encoding": self.encoding,
                "has_header": self.has_header,
                **values,
            }
        )
