# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from datetime import timedelta

from odoo import fields

from .common import DataImportCase


class TestDataImportClose(DataImportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, queue_job__no_delay=True))

    def _old(self, log, minutes=120):
        """Age a log and its units, as if nothing had touched them since."""
        then = fields.Datetime.now() - timedelta(minutes=minutes)
        log.date_start = then
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE data_import_unit SET write_date = %s WHERE log_id = %s",
            (then, log.id),
        )
        log.unit_ids.invalidate_recordset(["write_date"])
        return log

    def test_unit_without_a_job_is_given_up_after_the_grace_period(self):
        log = self._processing_log(["D-001", "D-002"])
        self._run_units(log.unit_ids[0])
        self._old(log, minutes=5)
        self._close()
        self.assertEqual(log.state, "processing")
        self._old(log)
        self._close()
        self.assertEqual(log.state, "partial")
        self.assertEqual(log.unit_ids[1].state, "failed")
        self.assertEqual(log.error_ids.reference, "D-002")

    def test_unit_with_a_live_job_is_left_alone(self):
        log = self._old(self._processing_log(["D-001"]))
        self.env["queue.job"].create(
            {
                "uuid": "test-running-unit",
                "model_name": "data.import.unit",
                "method_name": "_run",
                "records": log.unit_ids,
                "data_import_unit_id": log.unit_ids.id,
                "state": "started",
            }
        )
        triggers = self.env["ir.cron.trigger"].search_count([])
        self._close()
        self.assertEqual(log.state, "processing")
        self.assertEqual(log.unit_ids.state, "pending")
        # The check must not ask for itself again while it has nothing to do.
        self.assertEqual(self.env["ir.cron.trigger"].search_count([]), triggers)

    def test_log_that_was_never_parsed_is_closed(self):
        log = self._old(self._create_log())
        waiting = self._old(self._create_log())
        self.env["queue.job"].create(
            {
                "uuid": "test-waiting-parse",
                "model_name": "data.import.log",
                "method_name": "_parse_file",
                "records": waiting,
                "data_import_log_id": waiting.id,
                "state": "pending",
            }
        )
        self._close()
        self.assertEqual(log.state, "error")
        self.assertTrue(log.file_error)
        self.assertEqual(waiting.state, "pending")

    def test_only_an_incomplete_import_is_reported_on_the_log(self):
        log = self._processing_log(["D-001"])
        before = len(log.message_ids)
        self._run_units(log.unit_ids)
        self._close()
        self.assertEqual(len(log.message_ids), before)
        failed = self._processing_log(["D-001"])
        errors = [{"reference": "D-001", "error_message": "unknown product"}]
        self._run_units(failed.unit_ids, errors)
        self._close()
        self.assertEqual(failed.state, "error")
        self.assertIn("unknown product", failed.message_ids[0].body)
