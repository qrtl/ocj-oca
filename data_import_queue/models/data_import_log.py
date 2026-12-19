# Copyright 2020-2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

import base64
import csv
import datetime
import hashlib
import io
import logging

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.queue_job.exception import RetryableJobError

from .data_import_unit import LIVE_JOB_STATES

_logger = logging.getLogger(__name__)

UNIT_STATES = ("pending", "done", "rejected", "failed")

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None


class DataImportLog(models.Model):
    _name = "data.import.log"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _description = "Data Import Log"
    _rec_name = "file_name"
    _order = "id DESC"

    company_id = fields.Many2one(
        "res.company", "Company", default=lambda self: self.env.company
    )
    attachment_id = fields.Many2one(
        "ir.attachment", string="File", readonly=True, ondelete="restrict"
    )
    file_name = fields.Char(related="attachment_id.name", store=True)
    file_data = fields.Binary(related="attachment_id.datas", string="File Content")
    content_hash = fields.Char(
        readonly=True,
        index=True,
        help="SHA-256 of the file content, used to recognize a file that was "
        "sent before.",
    )
    file_format = fields.Selection(
        [("csv", "CSV"), ("xlsx", "Excel")], required=True, default="csv"
    )
    encoding = fields.Char(
        default="utf-8",
        help="Character encoding of the source file. Ignored for Excel files.",
    )
    has_header = fields.Boolean(
        default=True,
        help="Whether the first row of the file holds the column names.",
    )
    profile_id = fields.Many2one(
        "data.import.profile",
        string="Import Profile",
        readonly=True,
        index=True,
        ondelete="restrict",
        help="What the file carries, which decides how it is read and how its "
        "units are imported.",
    )
    state = fields.Selection(
        [
            ("pending", "Pending"),
            ("processing", "Processing"),
            ("done", "Done"),
            ("partial", "Partially Imported"),
            ("error", "Error"),
        ],
        string="Status",
        required=True,
        default="pending",
        readonly=True,
        tracking=True,
    )
    fieldnames = fields.Json(readonly=True)
    unit_ids = fields.One2many("data.import.unit", "log_id", string="Unit Details")
    unit_total = fields.Integer(
        "Units",
        compute="_compute_unit_counts",
        help="Number of units the file was split into. A unit is the rows "
        "imported together, such as the rows of one document or one serial.",
    )
    unit_failed = fields.Integer(
        "Not Imported",
        compute="_compute_unit_counts",
        help="Units that were not imported: those rejected for their data, and "
        "those whose job crashed or was lost. Their rows go to the rejected file.",
    )
    file_error = fields.Boolean(
        "Unreadable",
        readonly=True,
        help="Set when the file itself could not be read, as opposed to some of "
        "its units being rejected.",
    )
    date_start = fields.Datetime(
        "Started On", readonly=True, default=fields.Datetime.now
    )
    date_done = fields.Datetime("Finished On", readonly=True)
    error_ids = fields.One2many("data.import.error", "log_id", string="Log Lines")

    @api.depends("unit_ids.state")
    def _compute_unit_counts(self):
        counts = {
            (log.id, state): count
            for log, state, count in self.env["data.import.unit"]._read_group(
                [("log_id", "in", self.ids)], ["log_id", "state"], ["__count"]
            )
        }
        for log in self:
            by_state = {state: counts.get((log.id, state), 0) for state in UNIT_STATES}
            log.unit_total = sum(by_state.values())
            log.unit_failed = by_state["rejected"] + by_state["failed"]

    def _content_hash(self, content):
        """Return the hash identifying a file content."""
        return hashlib.sha256(content).hexdigest()

    def _enqueue_parse(self):
        """Schedule the parsing of a file that has just been taken in."""
        self.ensure_one()
        description = self.env._("Parse %(file)s", file=self.file_name)
        self.with_delay(description=description)._parse_file()

    def _job_store_values(self, job):
        return {"data_import_log_id": self.id}

    def _normalize_cell(self, value):
        """Return a spreadsheet cell as the string a CSV would have held."""
        if value is None:
            return ""
        if isinstance(value, bool):
            return str(value)
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        if isinstance(value, (datetime.datetime, datetime.date)):
            return value.isoformat()
        return str(value).strip()

    def _read_rows_csv(self, content):
        """Return the rows of a CSV file, as lists of strings."""
        # utf-8-sig also covers plain utf-8, and keeps a BOM out of the first cell.
        encoding = self.encoding or "utf-8"
        if encoding.lower().replace("_", "-") == "utf-8":
            encoding = "utf-8-sig"
        try:
            text = content.decode(encoding)
        except (UnicodeDecodeError, LookupError) as err:
            raise UserError(
                self.env._(
                    "File %(name)s could not be read as %(encoding)s: %(error)s",
                    name=self.file_name,
                    encoding=self.encoding,
                    error=err,
                )
            ) from err
        return [
            [self._normalize_cell(value) for value in row]
            for row in csv.reader(io.StringIO(text))
        ]

    def _read_rows_xlsx(self, content):
        """Return the rows of an Excel file, as lists of strings."""
        if openpyxl is None:  # pragma: no cover
            raise UserError(
                self.env._(
                    "The openpyxl library is required to read %(name)s.",
                    name=self.file_name,
                )
            )
        workbook = openpyxl.load_workbook(
            io.BytesIO(content), read_only=True, data_only=True
        )
        sheet = workbook[workbook.sheetnames[0]]
        rows = []
        for row in sheet.iter_rows(values_only=True):
            values = [self._normalize_cell(cell) for cell in row]
            if not any(values):  # trailing rows Excel keeps around
                continue
            rows.append(values)
        workbook.close()
        return rows

    def _read_rows(self):
        """Return the file content as ``(fieldnames, rows)``.

        Rows are dicts of strings. They are keyed by the columns of the import
        profile: in their order when none has a header, by the header each gives
        otherwise. Without columns, they are keyed by the header row.
        """
        self.ensure_one()
        content = base64.b64decode(self.attachment_id.datas or b"")
        raw_rows = getattr(self, f"_read_rows_{self.file_format}")(content)
        columns = self.profile_id.column_ids
        by_label = {column.label: column.name for column in columns if column.label}
        if columns and not by_label:
            fieldnames = columns.mapped("name")
            data_rows = raw_rows[1:] if self.has_header else raw_rows
        elif raw_rows:
            missing = by_label.keys() - set(raw_rows[0])
            if missing:
                raise UserError(
                    self.env._(
                        "The file has no column %(column)s.",
                        column=", ".join(sorted(missing)),
                    )
                )
            fieldnames = [by_label.get(label, label) for label in raw_rows[0]]
            data_rows = raw_rows[1:]
        else:
            return [], []
        rows = [
            dict(zip(fieldnames, values, strict=False))
            for values in data_rows
            if any(values)
        ]
        return fieldnames, rows

    def _typed_rows(self, rows):
        """Return ``(rows, errors)``: the values as the types of their columns.

        A value its column does not allow is an error, for ``data.import.error``;
        its row is counted within the rows given.
        """
        self.ensure_one()
        columns = self.profile_id.column_ids
        typed_rows, errors = [], []
        # An empty list is stored as no value.
        for index, row in enumerate(rows or [], start=1):
            typed = dict(row)
            for column in columns:
                value = row.get(column.name) or ""
                try:
                    if not value and column.required:
                        raise ValueError(value)
                    if value or column.value_type == "text":
                        typed[column.name] = column._convert(value)
                    else:
                        typed[column.name] = None
                except ValueError:
                    kind = dict(column._fields["value_type"].selection)
                    errors.append(
                        {
                            "error_message": self.env._(
                                "Row %(row)s, %(column)s: %(value)s is not "
                                "accepted (%(kind)s).",
                                row=index,
                                column=column.name,
                                value=value or self.env._("no value"),
                                kind=kind[column.value_type],
                            ),
                        }
                    )
            typed_rows.append(typed)
        return typed_rows, errors

    def _group_rows(self, fieldnames, rows):
        """Return the units of the file as ``{key: rows}``.

        A unit is what the import is atomic over: the rows sharing a value in
        the unit column of the import profile, and every row where it has none.
        Override to group rows another way.
        """
        column = self.profile_id.unit_column
        if not column:
            return {str(index): [row] for index, row in enumerate(rows, start=1)}
        if rows and column not in fieldnames:
            # Each row would pass for a unit of its own, and a document be
            # imported in part.
            raise UserError(
                self.env._("The file has no column %(column)s.", column=column)
            )
        units = {}
        for index, row in enumerate(rows, start=1):
            # A row without the value cannot be attached to a unit, so it is
            # one of its own.
            units.setdefault(row.get(column) or f"?{index}", []).append(row)
        return units

    def _parse_file(self):
        """Read the file, split it into units, and schedule them."""
        self.ensure_one()
        if self.state != "pending":
            raise UserError(
                self.env._(
                    "Import log %(name)s is in state %(state)s and cannot be parsed.",
                    name=self.display_name,
                    state=self.state,
                )
            )
        try:
            fieldnames, rows = self._read_rows()
            groups = self._group_rows(fieldnames, rows)
        except RetryableJobError:
            raise
        except Exception as err:
            # A reader raises whatever its library raises, so this cannot be
            # narrowed: anything uncaught would leave the file unparsed.
            _logger.exception("%s could not be parsed.", self.file_name)
            self._fail_file(str(err) or err.__class__.__name__)
            return
        self.write({"state": "processing", "fieldnames": fieldnames})
        units = self.env["data.import.unit"].create(
            [
                {"log_id": self.id, "key": key, "rows": unit_rows}
                for key, unit_rows in groups.items()
            ]
        )
        for unit in units:
            unit._enqueue()
        if not units:
            self._finalize()

    def _fail_file(self, reason):
        """Record a file that could not be read, and close it."""
        self.ensure_one()
        self.env["data.import.error"].create(
            {"log_id": self.id, "error_message": reason}
        )
        self.write({"file_error": True, "state": "processing"})
        self._finalize()

    def _import_unit(self, unit_key, rows):
        """Import one unit of the file, and return the errors it was rejected for.

        Calls ``_import_unit_<code>`` for the code of the import profile, to be
        implemented by the module that adds the code: return an empty list
        when the unit is imported, values for ``data.import.error`` when it is
        rejected, and raise ``RetryableJobError`` when the failure is transient.
        """
        self.ensure_one()
        code = self.profile_id.code
        handler = getattr(self, f"_import_unit_{code}", None)
        if not code or handler is None:
            raise NotImplementedError(
                f"No import for {code or 'a file without profile'}"
            )
        return handler(unit_key, rows)

    def _current_job(self):
        """Return the job running this method, if it is running in one."""
        uuid = self.env.context.get("job_uuid")
        if not uuid:
            return self.env["queue.job"]
        return self.env["queue.job"].sudo().search([("uuid", "=", uuid)], limit=1)

    @api.model
    def _trigger_close(self):
        """Ask for the closing check to run once this transaction is committed."""
        self.env.ref("data_import_queue.data_import_log_cron_close")._trigger()

    def _outcome_state(self):
        if self.file_error:
            return "error"
        if not self.unit_total:
            return "done"
        if self.unit_failed >= self.unit_total:
            return "error"
        if self.unit_failed:
            return "partial"
        return "done"

    def _finalize_file(self):
        """Hook for disposing of the source file, extended where it is stored."""

    def _notify_outcome(self):
        """Report an import that did not fully succeed.

        Posted on the log, so the recipients are whoever follows it.
        """
        self.ensure_one()
        body = Markup("<p>%s</p>") % self.env._(
            "%(failed)s of %(total)s units of %(file)s could not be imported.",
            failed=self.unit_failed,
            total=self.unit_total,
            file=self.file_name,
        )
        errors = self.error_ids[:10]
        if errors:
            body += Markup("<ul>%s</ul>") % Markup("").join(
                Markup("<li>%s</li>")
                % (
                    f"{error.reference}: {error.error_message}"
                    if error.reference
                    else error.error_message
                )
                for error in errors
            )
        self.message_post(body=body, subtype_xmlid="mail.mt_comment")

    def _finalize(self):
        """Close the log; guarded on the state, so it cannot be closed twice."""
        self.ensure_one()
        if self.state != "processing":
            return
        state = self._outcome_state()
        self.write({"state": state, "date_done": fields.Datetime.now()})
        self._finalize_file()
        if state != "done":
            self._notify_outcome()

    def _rejected_rows(self):
        """Return ``(fieldnames, rows)`` of the units that were not imported."""
        self.ensure_one()
        units = self.unit_ids.filtered(lambda u: u.state in ("rejected", "failed"))
        return self.fieldnames or [], [row for unit in units for row in unit.rows]

    def _rejected_file(self):
        """Return ``(name, content)`` for the rejected units, or ``None``."""
        self.ensure_one()
        fieldnames, rows = self._rejected_rows()
        if not rows:
            return None
        return self.file_name, self._write_rows(fieldnames, rows)

    def _header_row(self, fieldnames):
        """Return the header row of the file the names were read from."""
        labels = {
            column.name: column.label
            for column in self.profile_id.column_ids
            if column.label
        }
        return [labels.get(name, name) for name in fieldnames]

    def _write_rows_csv(self, fieldnames, rows):
        """Return the rows as a CSV file, in the shape the source came in."""
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, lineterminator="\r\n")
        if self.has_header:
            writer.writerow(self._header_row(fieldnames))
        for row in rows:
            writer.writerow([row.get(name, "") for name in fieldnames])
        return stream.getvalue().encode(self.encoding or "utf-8")

    def _write_rows_xlsx(self, fieldnames, rows):
        """Return the rows as an Excel file, in the shape the source came in."""
        if openpyxl is None:  # pragma: no cover
            raise UserError(self.env._("The openpyxl library is required."))
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        if self.has_header:
            sheet.append(self._header_row(fieldnames))
        for row in rows:
            sheet.append([row.get(name, "") for name in fieldnames])
        stream = io.BytesIO()
        workbook.save(stream)
        workbook.close()
        return stream.getvalue()

    def _write_rows(self, fieldnames, rows):
        """Return rows as a file of the same format the source came in."""
        self.ensure_one()
        return getattr(self, f"_write_rows_{self.file_format}")(fieldnames, rows)

    @api.model
    def _cron_close_logs(self, age_minutes=60):
        """Close the files none of whose units is pending any more.

        A unit or a file whose job was cancelled or deleted would wait for
        ever, so one left untouched for ``age_minutes`` is given up as failed.
        """
        deadline = fields.Datetime.now() - datetime.timedelta(minutes=age_minutes)
        live = [("state", "in", LIVE_JOB_STATES)]
        jobs = self.env["queue.job"].sudo()
        for log in self.search([("state", "=", "processing")]):
            pending = log.unit_ids.filtered(lambda u: u.state == "pending")
            stale = pending.filtered(lambda u: u.write_date < deadline)
            if stale:
                busy = jobs.search([("data_import_unit_id", "in", stale.ids), *live])
                lost = stale - busy.data_import_unit_id
                lost._fail(self.env._("The job of this unit was cancelled or is gone."))
                pending -= lost
            if not pending:
                try:
                    with self.env.cr.savepoint():
                        log._finalize()
                except Exception:
                    # Closing reaches out to where the file is stored, and a
                    # failure there must not keep the other files open.
                    _logger.exception("%s could not be closed.", log.display_name)
        unparsed = self.search(
            [("state", "=", "pending"), ("date_start", "<", deadline)]
        )
        parsing = jobs.search(
            [
                ("data_import_log_id", "in", unparsed.ids),
                ("method_name", "=", "_parse_file"),
                *live,
            ]
        )
        for log in unparsed - parsing.data_import_log_id:
            log._fail_file(self.env._("The file was taken in but never parsed."))
