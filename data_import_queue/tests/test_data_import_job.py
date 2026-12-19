# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

import io
from unittest.mock import patch

import openpyxl

from odoo.exceptions import UserError
from odoo.tools import mute_logger

from odoo.addons.queue_job.exception import RetryableJobError

from .common import MODEL, DataImportCase

REJECTED = [{"reference": "D-002", "error_message": "no matching order"}]


class TestDataImportJob(DataImportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Run the unit jobs inline instead of enqueuing them.
        cls.env = cls.env(context=dict(cls.env.context, queue_job__no_delay=True))

    def _failed_job(self, unit):
        job = self.env["queue.job"].create(
            {
                "uuid": f"test-unit-{unit.id}",
                "model_name": "data.import.unit",
                "method_name": "_run",
                "records": unit,
                "data_import_unit_id": unit.id,
                "data_import_log_id": unit.log_id.id,
                "state": "started",
                "exc_info": "Traceback: boom",
            }
        )
        job.write({"state": "failed"})
        return job

    def test_log_closes_once_every_unit_has_its_outcome(self):
        log = self._processing_log(["D-001", "D-002"])
        self._run_units(log.unit_ids[0])
        self._close()
        self.assertEqual(log.state, "processing")
        self._run_units(log.unit_ids[1])
        self._close()
        self.assertEqual(log.state, "done")
        self.assertFalse(log.error_ids)
        date_done = log.date_done
        log._finalize()
        self.assertEqual(log.date_done, date_done)

    def test_rejected_units_decide_the_state_of_the_file(self):
        log = self._processing_log(["D-001", "D-002"])
        self._run_units(log.unit_ids[0])
        self._run_units(log.unit_ids[1], REJECTED)
        self._close()
        self.assertEqual(log.state, "partial")
        self.assertEqual(log.unit_failed, 1)
        self.assertEqual(log.error_ids.error_message, "no matching order")
        self.assertEqual(log.error_ids.unit_id, log.unit_ids[1])
        every = self._processing_log(["D-001"])
        self._run_units(every.unit_ids, REJECTED)
        self._close()
        self.assertEqual(every.state, "error")

    def test_transient_failure_leaves_the_unit_pending(self):
        log = self._processing_log(["D-001"])
        with patch(f"{MODEL}._import_unit", side_effect=RetryableJobError("locked")):
            with self.assertRaises(RetryableJobError):
                log.unit_ids._run()
        self._close()
        self.assertEqual(log.unit_ids.state, "pending")
        self.assertEqual(log.state, "processing")

    def test_failed_job_fails_its_unit(self):
        log = self._processing_log(["D-001", "D-002"])
        self._run_units(log.unit_ids[0])
        self._failed_job(log.unit_ids[1])
        self.assertEqual(log.unit_ids[1].state, "failed")
        self.assertEqual(log.error_ids.reference, "D-002")
        self.assertIn("boom", log.error_ids.error_message)
        self._close()
        self.assertEqual(log.state, "partial")

    def test_job_requeued_by_hand_does_not_run_a_settled_unit(self):
        log = self._processing_log(["D-001", "D-002"])
        self._run_units(log.unit_ids[0])
        self._failed_job(log.unit_ids[1])
        with patch(f"{MODEL}._import_unit", return_value=[]) as import_unit:
            log.unit_ids[0]._run()
            log.unit_ids[1]._run()
        import_unit.assert_not_called()
        self.assertEqual(log.unit_ids.mapped("state"), ["done", "failed"])

    def test_retry_corrects_a_closed_log(self):
        log = self._create_log(content=b"key,qty\nD-1,2\nD-2,3\n")

        def only_second(self, unit_key, rows):
            return REJECTED if unit_key == "2" else []

        with patch(f"{MODEL}._import_unit", only_second):
            log._parse_file()
        self._close()
        self.assertEqual(log.state, "partial")
        self.assertTrue(log._rejected_file())
        with patch(f"{MODEL}._import_unit", return_value=[]):
            log.unit_ids[1].action_retry()
        self.assertEqual(log.state, "processing")
        self._close()
        self.assertEqual(log.state, "done")
        self.assertEqual(log.unit_failed, 0)
        self.assertFalse(log.error_ids)
        self.assertIsNone(log._rejected_file())

    def test_retry_rejected_again_keeps_one_failure(self):
        log = self._processing_log(["D-002"])
        self._run_units(log.unit_ids, REJECTED)
        self._close()
        with patch(f"{MODEL}._import_unit", return_value=REJECTED):
            log.unit_ids.action_retry()
        self._close()
        self.assertEqual(log.state, "error")
        self.assertEqual(log.unit_failed, 1)
        self.assertEqual(len(log.error_ids), 1)

    def test_retry_is_refused_for_an_imported_unit_or_an_open_file(self):
        log = self._processing_log(["D-001", "D-002", "D-003"])
        self._run_units(log.unit_ids[0])
        self._run_units(log.unit_ids[1], REJECTED)
        with self.assertRaises(UserError):
            log.unit_ids[1].action_retry()
        self._run_units(log.unit_ids[2])
        self._close()
        with self.assertRaises(UserError):
            log.unit_ids[0].action_retry()
        # A failed job requeued by hand is an attempt already under way.
        job = self._failed_job(log.unit_ids[1])
        job.state = "pending"
        with self.assertRaises(UserError):
            log.unit_ids[1].action_retry()

    def test_parse_file_makes_one_unit_per_row(self):
        log = self._create_log(content=b"a,b\n1,2\n3,4\n")
        with patch(f"{MODEL}._import_unit", return_value=[]) as import_unit:
            log._parse_file()
        self.assertEqual(log.unit_total, 2)
        self.assertEqual(
            log.unit_ids.mapped("rows"),
            [[{"a": "1", "b": "2"}], [{"a": "3", "b": "4"}]],
        )
        self.assertEqual(import_unit.call_count, 2)
        self._close()
        self.assertEqual(log.state, "done")

    def test_parse_file_groups_rows_by_the_unit_column(self):
        # The second row has no key: it is a unit of its own, not a member of
        # an unnamed one.
        import_type = self.env["data.import.type"].create(
            {"name": "Feed", "unit_column": "key"}
        )
        log = import_type._take_in("feed.csv", b"key,qty\nD-1,2\n,5\nD-1,3\nD-2,4\n")
        with patch(f"{MODEL}._import_unit", return_value=[]):
            log._parse_file()
        self.assertEqual(log.unit_ids.mapped("key"), ["D-1", "?2", "D-2"])
        self.assertEqual(len(log.unit_ids[0].rows), 2)
        # Without the column no row can be grouped, so nothing is imported.
        log = import_type._take_in("renamed.csv", b"ref,qty\nD-1,2\n")
        with mute_logger("odoo.addons.data_import_queue.models.data_import_log"):
            log._parse_file()
        self.assertEqual((log.state, log.unit_total), ("error", 0))

    def test_unit_with_a_value_of_the_wrong_type_is_rejected_unimported(self):
        import_type = self.env["data.import.type"].create(
            {
                "name": "Feed",
                "unit_column": "key",
                "column_ids": self._columns(
                    {"name": "key", "label": "key"},
                    {"name": "qty", "label": "qty", "value_type": "integer"},
                ),
            }
        )
        log = import_type._take_in("feed.csv", b"key,qty\nD-1,2\nD-2,two\n")
        with patch(f"{MODEL}._import_unit", return_value=[]) as import_unit:
            log._parse_file()
        import_unit.assert_called_once_with("D-1", [{"key": "D-1", "qty": 2}])
        self.assertEqual(log.unit_ids.mapped("state"), ["done", "rejected"])
        self.assertEqual(log.error_ids.reference, "D-2")

    def test_empty_file_is_done_not_error(self):
        log = self._create_log(content=b"a,b\n")
        log._parse_file()
        self.assertEqual(log.unit_total, 0)
        self.assertEqual(log.state, "done")
        self.assertFalse(log.error_ids)

    @mute_logger("odoo.addons.data_import_queue.models.data_import_log")
    def test_unreadable_file_is_flagged_and_closed(self):
        # Latin-1 content read as UTF-8, then not an Excel file at all.
        csv_log = self._create_log(content="réf,qty\nD-1,2\n".encode("iso-8859-1"))
        xlsx_log = self._create_log(
            content=b"not an excel file", file_name="feed.xlsx", file_format="xlsx"
        )
        for log in csv_log, xlsx_log:
            log._parse_file()
            self.assertTrue(log.file_error)
            self.assertEqual(log.state, "error")
            self.assertEqual(log.unit_total, 0)
            self.assertTrue(log.error_ids)

    @mute_logger("odoo.addons.data_import_queue.models.data_import_log")
    def test_grouping_that_raises_closes_the_file(self):
        log = self._create_log()

        def boom(self, fieldnames, rows):
            raise ValueError("cannot group these rows")

        with patch(f"{MODEL}._group_rows", boom):
            log._parse_file()
        self.assertTrue(log.file_error)
        self.assertEqual(log.state, "error")
        self.assertIn("cannot group", log.error_ids.error_message)

    def test_transient_parse_failure_is_retried(self):
        log = self._create_log()
        with patch(f"{MODEL}._read_rows", side_effect=RetryableJobError("locked")):
            with self.assertRaises(RetryableJobError):
                log._parse_file()
        self.assertFalse(log.file_error)
        self.assertEqual(log.state, "pending")

    def test_rejected_units_are_written_back(self):
        log = self._create_log(content=b"key,qty\nD-1,2\nD-2,3\n")

        def only_second(self, unit_key, rows):
            return REJECTED if unit_key == "2" else []

        with patch(f"{MODEL}._import_unit", only_second):
            log._parse_file()
        fieldnames, rows = log._rejected_rows()
        self.assertEqual(fieldnames, ["key", "qty"])
        self.assertEqual(rows, [{"key": "D-2", "qty": "3"}])
        self.assertEqual(log._rejected_file()[1], b"key,qty\r\nD-2,3\r\n")
        imported = self._create_log(content=b"key,qty\nD-1,2\n")
        with patch(f"{MODEL}._import_unit", return_value=[]):
            imported._parse_file()
        self.assertIsNone(imported._rejected_file())

    def test_rejected_units_are_written_back_as_xlsx(self):
        workbook = openpyxl.Workbook()
        workbook.active.append(["key", "qty"])
        workbook.active.append(["D-1", 2])
        stream = io.BytesIO()
        workbook.save(stream)
        log = self._create_log(
            content=stream.getvalue(), file_name="feed.xlsx", file_format="xlsx"
        )
        with patch(f"{MODEL}._import_unit", return_value=REJECTED):
            log._parse_file()
        back = openpyxl.load_workbook(io.BytesIO(log._rejected_file()[1]))
        self.assertEqual(
            [list(r) for r in back.active.iter_rows(values_only=True)],
            [["key", "qty"], ["D-1", "2"]],
        )
