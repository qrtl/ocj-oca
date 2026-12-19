# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

import datetime
import io

import openpyxl

from odoo.exceptions import UserError, ValidationError

from .common import DataImportCase

HEADER = ["reference", "quantity"]
# A name outside ASCII, so the encoding of the file actually matters.
ROWS = [
    {"reference": "D-001", "quantity": "3"},
    {"reference": "D-002", "quantity": "12"},
]
CSV_TEXT = "reference,quantity\nD-001,3\nD-002,12\n"
LATIN_TEXT = "reference,quantité\nD-001,3\nD-002,12\n"
LATIN_HEADER = ["reference", "quantité"]
LATIN_ROWS = [
    {"reference": "D-001", "quantité": "3"},
    {"reference": "D-002", "quantité": "12"},
]


class TestDataImportReader(DataImportCase):
    def _xlsx_bytes(self):
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.append(HEADER)
        sheet.append(["D-001", 3])
        # Excel hands integers back as floats; the reader must still yield "12".
        sheet.append(["D-002", 12.0])
        stream = io.BytesIO()
        workbook.save(stream)
        return stream.getvalue()

    def _typed_log(self, columns=("reference", "quantity"), **vals):
        import_type = self.env["data.import.type"].create(
            {"name": "Feed", "column_ids": self._columns(*columns)}
        )
        return self._create_log(type_id=import_type.id, **vals)

    def test_read_csv_utf8(self):
        log = self._create_log(content=CSV_TEXT.encode("utf-8"))
        self.assertEqual(log._read_rows(), (HEADER, ROWS))

    def test_read_csv_strips_bom(self):
        log = self._create_log(content=CSV_TEXT.encode("utf-8-sig"))
        fieldnames, rows = log._read_rows()
        self.assertEqual(fieldnames, HEADER)
        self.assertEqual(rows, ROWS)

    def test_read_csv_in_another_encoding(self):
        log = self._create_log(
            content=LATIN_TEXT.encode("iso-8859-1"), encoding="iso-8859-1"
        )
        self.assertEqual(log._read_rows(), (LATIN_HEADER, LATIN_ROWS))

    def test_read_csv_wrong_encoding_is_reported(self):
        log = self._create_log(content=LATIN_TEXT.encode("iso-8859-1"))
        with self.assertRaises(UserError):
            log._read_rows()

    def test_read_csv_empty_file(self):
        log = self._create_log(content=b"")
        self.assertEqual(log._read_rows(), ([], []))

    def test_read_xlsx_matches_csv(self):
        log = self._create_log(
            content=self._xlsx_bytes(), file_name="feed.xlsx", file_format="xlsx"
        )
        self.assertEqual(log._read_rows(), (HEADER, ROWS))

    def test_columns_read_by_position_ignore_the_header(self):
        # The header says something else entirely; position is what counts.
        content = b"A,B\nD-001,3\nD-002,12\n"
        log = self._typed_log(content=content)
        self.assertEqual(log._read_rows(), (HEADER, ROWS))

    def test_columns_by_position_without_a_header(self):
        content = b"D-001,3\nD-002,12\n"
        log = self._typed_log(content=content, has_header=False)
        self.assertEqual(log._read_rows(), (HEADER, ROWS))

    def test_columns_by_position_in_xlsx(self):
        log = self._typed_log(
            content=self._xlsx_bytes(), file_name="positional.xlsx", file_format="xlsx"
        )
        self.assertEqual(log._read_rows(), (HEADER, ROWS))

    def test_blank_rows_are_dropped(self):
        content = b"reference,quantity\nD-001,3\n,\nD-002,12\n"
        log = self._create_log(content=content)
        self.assertEqual(log._read_rows(), (HEADER, ROWS))

    def test_type_without_header_needs_its_columns(self):
        # Its first row would be taken for the header, and lost as data.
        import_type = self.env["data.import.type"].create({"name": "Feed"})
        with self.assertRaises(ValidationError):
            import_type.has_header = False
        import_type.write(
            {"has_header": False, "column_ids": self._columns("reference")}
        )
        # Read by header or by position, not some of each.
        with self.assertRaises(ValidationError):
            import_type.column_ids = self._columns({"name": "qty", "label": "Qty"})

    def test_columns_found_by_their_header(self):
        columns = (
            {"name": "quantity", "label": "Qty"},
            {"name": "reference", "label": "Ref"},
        )
        log = self._typed_log(columns, content=b"Ref,Note,Qty\nD-001,x,3\n")
        row = {"reference": "D-001", "Note": "x", "quantity": "3"}
        self.assertEqual(log._read_rows(), (["reference", "Note", "quantity"], [row]))
        # The rejected file carries the header the file came with.
        self.assertEqual(
            log._write_rows(["reference", "Note", "quantity"], [row]),
            b"Ref,Note,Qty\r\nD-001,x,3\r\n",
        )
        log = self._typed_log(columns, content=b"Ref,Note\nD-001,x\n")
        with self.assertRaisesRegex(UserError, "Qty"):
            log._read_rows()

    def test_values_are_handed_over_as_the_type_of_their_column(self):
        log = self._typed_log(
            (
                {"name": "reference", "required": True},
                {"name": "quantity", "value_type": "integer"},
                {"name": "price", "value_type": "decimal"},
                {"name": "shipped", "value_type": "date"},
                {"name": "packed", "value_type": "datetime"},
            )
        )
        row = {
            "reference": "D-001",
            "quantity": "3",
            "price": "1.5",
            "shipped": "2026/1/5",
            "packed": "2026-01-05T09:30:00",
            "extra": "kept",
        }
        typed, errors = log._typed_rows([row, {"reference": "D-002"}])
        self.assertFalse(errors)
        self.assertEqual(
            typed[0],
            {
                "reference": "D-001",
                "quantity": 3,
                "price": 1.5,
                "shipped": datetime.date(2026, 1, 5),
                "packed": datetime.datetime(2026, 1, 5, 9, 30),
                "extra": "kept",
            },
        )
        self.assertIsNone(typed[1]["quantity"])
        # Excel hands a date back as a timestamp.
        excel = {"reference": "D-003", "shipped": "2026-01-05T00:00:00"}
        self.assertEqual(log._typed_rows([excel])[0][0]["shipped"].day, 5)
        bad = {"quantity": "3.5", "price": "x", "shipped": "5/1/2026", "packed": "9:30"}
        _typed, errors = log._typed_rows([bad])
        self.assertEqual(len(errors), 5)
        self.assertIn("Row 1, reference: no value", errors[0]["error_message"])
