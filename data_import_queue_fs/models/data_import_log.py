# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

import logging

from odoo import fields, models

_logger = logging.getLogger(__name__)


class DataImportLog(models.Model):
    _inherit = "data.import.log"

    pickup_id = fields.Many2one(
        "data.import.pickup", string="Pick-up", readonly=True, ondelete="restrict"
    )

    def _write_rejected_file(self):
        """Write the units that were rejected, for the sender to resend.

        Only those: the rest of the file was imported.
        """
        self.ensure_one()
        rejected = self._rejected_file()
        if not rejected:
            return
        name, content = rejected
        with self.pickup_id.backend_id.fs.open(
            f"{self.pickup_id.path_error}/{name}", "wb"
        ) as fh:
            fh.write(content)

    def _is_imported_copy(self, path):
        """Return whether the file at ``path`` is the one this log imported."""
        self.ensure_one()
        with self.pickup_id.backend_id.fs.open(path, "rb") as fh:
            return self._content_hash(fh.read()) == self.content_hash

    def _finalize_file(self):
        """Release the source file once the import is over.

        A file that was read is filed as done whatever came of its units; one
        that could not be read is isolated whole, having no units to isolate.
        """
        super()._finalize_file()
        pickup = self.pickup_id
        if not pickup:
            return
        fs = pickup.backend_id.fs
        if not self.file_error:
            # Whatever became of the source since: the units were rejected
            # even if their file is gone or was replaced.
            self._write_rejected_file()
        if self.search_count(
            [
                ("pickup_id", "=", pickup.id),
                ("file_name", "=", self.file_name),
                ("state", "in", ["pending", "processing"]),
                ("id", ">", self.id),
            ],
            limit=1,
        ):
            # Closed again after a retry: the file held under this name is the
            # one a later import is reading.
            return
        source = pickup._held_path(self.file_name)
        if not fs.exists(source):
            _logger.warning("%s is gone, nothing to move.", source)
            return
        if not pickup.path_processing and not self._is_imported_copy(source):
            # Left in the incoming directory, the file was replaced while it
            # was being imported. The new copy is for the next scan to take.
            _logger.info("%s was replaced during its import, left in place.", source)
            return
        target = pickup.path_error if self.file_error else pickup.path_done
        fs.mv(source, f"{target}/{self.file_name}")
