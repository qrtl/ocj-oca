# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from odoo.tools import sql


def migrate(cr, version):
    """Follow the rename of the import type to import profile."""
    if not sql.column_exists(cr, "data_import_pickup", "type_id"):
        return
    sql.rename_column(cr, "data_import_pickup", "type_id", "profile_id")
    cr.execute(
        """
        UPDATE ir_model_fields
           SET name = 'profile_id'
         WHERE name = 'type_id'
           AND model = 'data.import.pickup'
        """
    )
    cr.execute(
        """
        UPDATE ir_model_data
           SET name = 'field_data_import_pickup__profile_id'
         WHERE module = 'data_import_queue_fs'
           AND name = 'field_data_import_pickup__type_id'
        """
    )
