# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

import base64
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user

from .common import MODEL


class TestDataImportUpload(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, queue_job__no_delay=True))
        cls.profile = cls.env["data.import.profile"].create(
            {
                "name": "Feed",
                "encoding": "cp932",
                "column_ids": [
                    Command.create({"name": "doc"}),
                    Command.create({"name": "qty"}),
                ],
            }
        )
        cls.user = new_test_user(
            cls.env,
            login="import_uploader",
            groups="base.group_user,data_import_queue.group_data_import_upload",
        )

    def _upload(self, content):
        wizard = self.env["data.import.upload"].with_user(self.user)
        return wizard.create(
            {
                "profile_id": self.profile.id,
                "file": base64.b64encode(content),
                "file_name": "feed.csv",
            }
        )

    def test_uploaded_file_is_imported_as_its_type_says(self):
        # The uploader cannot write on logs: the import still has to run.
        with patch(f"{MODEL}._import_unit", return_value=[]) as import_unit:
            action = self._upload("A,B\nD-1,数量\n".encode("cp932")).action_import()
        log = self.env["data.import.log"].browse(action["res_id"])
        self.assertEqual(log.profile_id, self.profile)
        self.assertEqual(log.create_uid, self.user)
        self.assertEqual(log.unit_ids.rows, [{"doc": "D-1", "qty": "数量"}])
        import_unit.assert_called_once()
        # Reading the logs does not give the right to import.
        reader = new_test_user(
            self.env,
            login="import_reader",
            groups="base.group_user,data_import_queue.group_data_import_log",
        )
        with self.assertRaises(AccessError):
            self.env["data.import.upload"].with_user(reader).create({})

    def test_file_imported_in_full_is_refused(self):
        with patch(f"{MODEL}._import_unit", return_value=[]):
            action = self._upload(b"A,B\nD-1,2\n").action_import()
            log = self.env["data.import.log"].browse(action["res_id"])
            log._cron_close_logs()
            self.assertEqual(log.state, "done")
            with self.assertRaises(UserError):
                self._upload(b"A,B\nD-1,2\n").action_import()
            # What another company imported is not this one's business.
            other = self.env["res.company"].create({"name": "Other Company"})
            self.user.write({"company_ids": [Command.link(other.id)]})
            wizard = self._upload(b"A,B\nD-1,2\n").with_company(other)
            self.assertTrue(wizard.action_import()["res_id"])
