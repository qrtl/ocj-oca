# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user

from .common import DataImportCase


class TestDataImportLog(DataImportCase):
    def test_new_log_is_pending(self):
        log = self._create_log()
        self.assertEqual(log.state, "pending")
        self.assertEqual(log.file_name, "feed.csv")
        self.assertTrue(log.date_start)
        self.assertFalse(log.date_done)

    def test_same_file_can_be_logged_twice(self):
        # A sender resends a file to correct a unit of it, so the same content
        # has to be able to come in again; what must not import twice is the
        # unit, which the module consuming the log recognizes.
        first = self._create_log()
        second = self._create_log()
        self.env.flush_all()
        self.assertEqual(first.content_hash, second.content_hash)
        self.assertEqual(second.state, "pending")

    def test_only_the_import_group_reads_logs(self):
        log = self._create_log()
        self.env["data.import.error"].create(
            {"log_id": log.id, "error_message": "no matching order"}
        )
        outsider = new_test_user(self.env, login="import_outsider")
        with self.assertRaises(AccessError):
            log.with_user(outsider).read(["file_data"])
        with self.assertRaises(AccessError):
            log.error_ids.with_user(outsider).read(["error_message"])
        reader = new_test_user(
            self.env,
            login="import_reader",
            groups="base.group_user,data_import_queue.group_data_import_log",
        )
        self.assertTrue(log.with_user(reader).read(["file_data"])[0]["file_data"])
        # A forged log could make a file pass for imported already.
        with self.assertRaises(AccessError):
            log.with_user(reader).copy()

    def test_log_is_parsed_once(self):
        log = self._create_log()
        log._parse_file()
        with self.assertRaises(UserError):
            log._parse_file()
