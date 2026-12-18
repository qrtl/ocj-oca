# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from odoo import fields, models


class QueueJob(models.Model):
    _inherit = "queue.job"

    data_import_log_id = fields.Many2one(
        "data.import.log", readonly=True, index=True, ondelete="set null"
    )
    data_import_unit_id = fields.Many2one(
        "data.import.unit", readonly=True, index=True, ondelete="set null"
    )

    def write(self, vals):
        res = super().write(vals)
        if vals.get("state") == "failed":
            self._fail_data_imports()
        return res

    def _fail_data_imports(self):
        """Record the failure of an import job on what it was importing.

        A failing job's own transaction is rolled back before the failure is
        recorded, so its unit or file would otherwise stay pending.
        """
        for job in self:
            reason = job.exc_info or ""
            if job.data_import_unit_id.state == "pending":
                job.data_import_unit_id._fail(reason)
                job.data_import_log_id._trigger_close()
            elif (
                job.method_name == "_parse_file"
                and job.data_import_log_id.state == "pending"
            ):
                job.data_import_log_id._fail_file(reason)
