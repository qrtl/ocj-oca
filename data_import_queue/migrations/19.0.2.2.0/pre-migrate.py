# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from odoo.tools import SQL, sql

MODELS = (
    ("data.import.type.column", "data.import.profile.column"),
    ("data.import.type", "data.import.profile"),
)
TABLES = ("data_import_log", "data_import_profile_column", "data_import_upload")


def migrate(cr, version):
    """Rename the import type to import profile, keeping its records."""
    for old, new in MODELS:
        cr.execute("UPDATE ir_model SET model = %s WHERE model = %s", [new, old])
        cr.execute("UPDATE ir_model_fields SET model = %s WHERE model = %s", [new, old])
        cr.execute(
            "UPDATE ir_model_fields SET relation = %s WHERE relation = %s", [new, old]
        )
        cr.execute("UPDATE ir_model_data SET model = %s WHERE model = %s", [new, old])
        old_table, new_table = old.replace(".", "_"), new.replace(".", "_")
        if sql.table_exists(cr, old_table):
            cr.execute(
                SQL(
                    "ALTER TABLE %s RENAME TO %s",
                    SQL.identifier(old_table),
                    SQL.identifier(new_table),
                )
            )
            cr.execute(
                SQL(
                    "ALTER SEQUENCE %s RENAME TO %s",
                    SQL.identifier(f"{old_table}_id_seq"),
                    SQL.identifier(f"{new_table}_id_seq"),
                )
            )
    # The XML ids of the models, their fields and their selections, which the
    # modules extending them hold too.
    cr.execute(
        r"""
        UPDATE ir_model_data
           SET name = replace(name, 'data_import_type', 'data_import_profile')
         WHERE name LIKE '%data\_import\_type%'
        """
    )
    cr.execute(
        """
        UPDATE ir_model_fields
           SET name = 'profile_id'
         WHERE name = 'type_id'
           AND model IN ('data.import.log', 'data.import.profile.column',
                         'data.import.upload')
        """
    )
    cr.execute(
        """
        UPDATE ir_model_fields
           SET relation_field = 'profile_id'
         WHERE relation_field = 'type_id'
           AND model = 'data.import.profile'
        """
    )
    cr.execute(
        r"""
        UPDATE ir_model_data
           SET name = replace(name, '__type_id', '__profile_id')
         WHERE module = 'data_import_queue'
           AND name ~ '^field_data_import_(log|profile_column|upload)__type_id$'
        """
    )
    for table in TABLES:
        if sql.column_exists(cr, table, "type_id"):
            sql.rename_column(cr, table, "type_id", "profile_id")
