# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from odoo.tools import sql


def migrate(cr, version):
    """Move what a pick-up said about its files to an import type of its own."""
    if not sql.column_exists(cr, "data_import_pickup", "file_format"):
        return
    # import_type is added where a database predates it, to read both alike.
    cr.execute(
        """
        ALTER TABLE data_import_pickup
            ADD COLUMN IF NOT EXISTS type_id int4,
            ADD COLUMN IF NOT EXISTS import_type varchar
        """
    )
    cr.execute(
        """
        SELECT id, name, file_format, encoding, has_header, column_names,
               import_type
          FROM data_import_pickup
         WHERE type_id IS NULL
        """
    )
    for (
        pickup_id,
        name,
        file_format,
        encoding,
        has_header,
        names,
        code,
    ) in cr.fetchall():
        cr.execute(
            """
            INSERT INTO data_import_type
                (name, active, file_format, encoding, has_header, code,
                 create_uid, write_uid, create_date, write_date)
            VALUES (jsonb_build_object('en_US', %s), TRUE, %s, %s, %s, %s,
                    1, 1, now() AT TIME ZONE 'UTC', now() AT TIME ZONE 'UTC')
            RETURNING id
            """,
            [name, file_format, encoding, has_header, code],
        )
        type_id = cr.fetchone()[0]
        cr.execute(
            "UPDATE data_import_pickup SET type_id = %s WHERE id = %s",
            [type_id, pickup_id],
        )
        # The base module is upgraded first: its types hold column records.
        columns = [line.strip() for line in (names or "").splitlines()]
        for sequence, column in enumerate(filter(None, columns), start=1):
            cr.execute(
                """
                INSERT INTO data_import_type_column
                    (type_id, sequence, name, value_type, required)
                VALUES (%s, %s, %s, 'text', FALSE)
                """,
                [type_id, sequence * 10, column],
            )
    cr.execute(
        """
        UPDATE data_import_log log
           SET type_id = pickup.type_id
          FROM data_import_pickup pickup
         WHERE log.pickup_id = pickup.id
           AND log.type_id IS NULL
        """
    )
