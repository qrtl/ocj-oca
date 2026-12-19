# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

import base64
from unittest.mock import patch

from odoo import Command
from odoo.tests import TransactionCase

MODEL = "odoo.addons.data_import_queue.models.data_import_log.DataImportLog"


class DataImportCase(TransactionCase):
    def _create_log(self, content=b"a,b\n1,2\n", file_name="feed.csv", **vals):
        attachment = self.env["ir.attachment"].create(
            {"name": file_name, "datas": base64.b64encode(content)}
        )
        log = self.env["data.import.log"]
        return log.create(
            dict(
                {
                    "attachment_id": attachment.id,
                    "content_hash": log._content_hash(content),
                },
                **vals,
            )
        )

    def _columns(self, *columns):
        """Return the commands for columns given as names or as values."""
        return [
            Command.create({"name": column} if isinstance(column, str) else column)
            for column in columns
        ]

    def _processing_log(self, keys, **vals):
        """Return a parsed log whose units are still pending."""
        log = self._create_log(**vals)
        log.state = "processing"
        self.env["data.import.unit"].create(
            [{"log_id": log.id, "key": key, "rows": []} for key in keys]
        )
        return log

    def _run_units(self, units, errors=()):
        with patch(f"{MODEL}._import_unit", return_value=list(errors)):
            for unit in units:
                unit._run()

    def _close(self):
        self.env["data.import.log"]._cron_close_logs()
