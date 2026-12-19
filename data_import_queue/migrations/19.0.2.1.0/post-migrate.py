# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from odoo.tools import sql


def migrate(cr, version):
    """Turn the column names of the import types into column records."""
    if not sql.column_exists(cr, "data_import_type", "column_names"):
        return
    cr.execute(
        """
        INSERT INTO data_import_type_column
                    (type_id, sequence, name, value_type, required)
        SELECT import_type.id, line.position * 10, btrim(line.name), 'text', FALSE
          FROM data_import_type import_type,
               regexp_split_to_table(import_type.column_names, E'\\n')
                   WITH ORDINALITY AS line (name, position)
         WHERE btrim(line.name) != ''
           AND NOT EXISTS (
               SELECT 1 FROM data_import_type_column existing
                WHERE existing.type_id = import_type.id
           )
        """
    )
