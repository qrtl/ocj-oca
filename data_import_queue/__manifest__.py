# Copyright 2020-2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Data Import Queue",
    "summary": "Import files in the background, with a log and errors per unit",
    "version": "19.0.2.2.1",
    "category": "Tools",
    "author": "Quartile, Odoo Community Association (OCA)",
    "maintainers": ["AungKoKoLin1997"],
    "website": "https://github.com/OCA/server-tools",
    "license": "LGPL-3",
    "depends": ["mail", "queue_job"],
    "external_dependencies": {"python": ["openpyxl"]},
    "data": [
        "security/data_import_security.xml",
        "security/ir.model.access.csv",
        "views/data_import_unit_views.xml",
        "views/data_import_log_views.xml",
        "views/data_import_profile_views.xml",
        "wizards/data_import_upload_views.xml",
        "data/ir_cron.xml",
    ],
    "installable": True,
}
