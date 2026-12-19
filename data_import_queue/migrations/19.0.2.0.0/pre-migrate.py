# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from odoo.tools import sql


def migrate(cr, version):
    # The field is removed, and its column with it: the units of the logs
    # there are rebuilt from it at the end of the upgrade.
    if sql.column_exists(cr, "data_import_error", "unit_key"):
        sql.rename_column(cr, "data_import_error", "unit_key", "legacy_unit_key")
