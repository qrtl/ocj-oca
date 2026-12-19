# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

from odoo.tools import sql


def migrate(cr, version):
    """Turn the column names of the import profiles into column records."""
    if not sql.column_exists(cr, "data_import_profile", "column_names"):
        return
    cr.execute(
        """
        INSERT INTO data_import_profile_column
                    (profile_id, sequence, name, value_type, required)
        SELECT profile.id, line.position * 10, btrim(line.name), 'text', FALSE
          FROM data_import_profile profile,
               regexp_split_to_table(profile.column_names, E'\\n')
                   WITH ORDINALITY AS line (name, position)
         WHERE btrim(line.name) != ''
           AND NOT EXISTS (
               SELECT 1 FROM data_import_profile_column existing
                WHERE existing.profile_id = profile.id
           )
        """
    )
