# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from odoo.tools import SQL, sql

INDEXES = (
    ("data_import_log__type_id_index", "data_import_log__profile_id_index"),
    (
        "data_import_type_column__type_id_index",
        "data_import_profile_column__profile_id_index",
    ),
)


def migrate(cr, version):
    """Leave one index on the columns renamed to profile_id."""
    for old, new in INDEXES:
        if not sql.index_exists(cr, old):
            continue
        if sql.index_exists(cr, new):
            cr.execute(SQL("DROP INDEX %s", SQL.identifier(old)))
        else:
            cr.execute(
                SQL(
                    "ALTER INDEX %s RENAME TO %s",
                    SQL.identifier(old),
                    SQL.identifier(new),
                )
            )
