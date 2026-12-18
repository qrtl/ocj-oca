# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

LIVE_JOB_STATES = ("pending", "enqueued", "started", "wait_dependencies")


class DataImportUnit(models.Model):
    _name = "data.import.unit"
    _description = "Data Import Unit"
    _rec_name = "key"
    _order = "id"

    log_id = fields.Many2one(
        "data.import.log", required=True, readonly=True, index=True, ondelete="cascade"
    )
    key = fields.Char(required=True, readonly=True)
    rows = fields.Json(readonly=True)
    rows_preview = fields.Html(compute="_compute_rows_preview", sanitize=False)
    state = fields.Selection(
        [
            ("pending", "Pending"),
            ("done", "Imported"),
            ("rejected", "Rejected"),
            ("failed", "Failed"),
        ],
        string="Status",
        required=True,
        default="pending",
        readonly=True,
        index=True,
    )
    error_ids = fields.One2many("data.import.error", "unit_id", string="Errors")
    job_ids = fields.One2many("queue.job", "data_import_unit_id", string="Jobs")

    @api.depends("rows", "log_id.fieldnames")
    def _compute_rows_preview(self):
        cell = Markup("<td>%s</td>")
        for unit in self:
            names = unit.log_id.fieldnames or list((unit.rows or [{}])[0])
            head = Markup("").join(Markup("<th>%s</th>") % name for name in names)
            body = Markup("").join(
                Markup("<tr>%s</tr>")
                % Markup("").join(cell % row.get(name, "") for name in names)
                for row in unit.rows or []
            )
            unit.rows_preview = Markup(
                '<table class="table table-sm table-bordered">'
                "<thead><tr>%s</tr></thead><tbody>%s</tbody></table>"
            ) % (head, body)

    def _job_store_values(self, job):
        return {"data_import_unit_id": self.id, "data_import_log_id": self.log_id.id}

    def _enqueue(self):
        self.ensure_one()
        description = self.env._(
            "Import %(file)s: %(unit)s", file=self.log_id.file_name, unit=self.key
        )
        self.with_delay(description=description)._run()

    def _create_errors(self, errors):
        self.ensure_one()
        self.env["data.import.error"].create(
            [dict(error, unit_id=self.id, log_id=self.log_id.id) for error in errors]
        )

    def _run(self):
        """Import the unit and record its outcome."""
        self.ensure_one()
        # A job requeued by hand must not run a unit that has its outcome.
        if self.state != "pending":
            return
        errors = self.log_id._import_unit(self.key, self.rows)
        self._create_errors(errors)
        self.state = "rejected" if errors else "done"
        self.log_id._trigger_close()

    def _fail(self, reason):
        """Give up the units whose job crashed or will never run."""
        for unit in self:
            unit._create_errors([{"reference": unit.key, "error_message": reason}])
        self.state = "failed"

    def action_retry(self):
        """Run again the units that were not imported, once their file is closed."""
        if self.filtered(lambda u: u.state not in ("rejected", "failed")):
            raise UserError(
                self.env._("Only a rejected or failed unit can be retried.")
            )
        if self.log_id.filtered(lambda log: log.state in ("pending", "processing")):
            raise UserError(self.env._("Wait for the import of the file to finish."))
        if (
            self.env["queue.job"]
            .sudo()
            .search_count(
                [
                    ("data_import_unit_id", "in", self.ids),
                    ("state", "in", LIVE_JOB_STATES),
                ],
                limit=1,
            )
        ):
            raise UserError(self.env._("A job of this unit is already waiting to run."))
        self.lock_for_update()
        self.error_ids.unlink()
        self.state = "pending"
        self.log_id.write({"state": "processing", "date_done": False})
        for unit in self:
            unit._enqueue()
