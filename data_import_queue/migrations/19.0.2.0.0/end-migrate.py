# Copyright 2026 Quartile (https://www.quartile.co)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

import logging

from odoo import SUPERUSER_ID, api
from odoo.tools import sql

_logger = logging.getLogger(__name__)

LIVE_JOB_STATES = ("pending", "enqueued", "started", "wait_dependencies")


def _old_jobs(env):
    """Return the jobs of the removed unit method, by log and unit key."""
    jobs = env["queue.job"].search(
        [("model_name", "=", "data.import.log"), ("method_name", "=", "_run_unit")]
    )
    by_log = {}
    for job in jobs:
        key = job.kwargs.get("unit_key")
        by_log.setdefault(job.records.id, {}).setdefault(key, env["queue.job"])
        by_log[job.records.id][key] |= job
    return by_log


def _link_parse_jobs(env):
    jobs = env["queue.job"].search(
        [("model_name", "=", "data.import.log"), ("method_name", "=", "_parse_file")]
    )
    for job in jobs:
        env.cr.execute(
            "UPDATE queue_job SET data_import_log_id = %s WHERE id = %s",
            (job.records.exists().id or None, job.id),
        )


def _rebuild_units(env, log, errors, jobs):
    """Create the units of a log read before units were recorded."""
    try:
        fieldnames, rows = log._read_rows()
        groups = log._group_rows(fieldnames, rows)
    except Exception:
        # A reader raises whatever its library raises.
        _logger.exception("Import log %s: no units rebuilt.", log.id)
        if log.state == "processing":
            # Left to the closing check, which closes it as unread.
            log.state = "pending"
        return
    log.fieldnames = fieldnames
    waiting = env["data.import.unit"]
    unknown = env["data.import.unit"]
    for key, unit_rows in groups.items():
        unit_jobs = jobs.get(str(key), env["queue.job"])
        job_states = set(unit_jobs.mapped("state"))
        state = "rejected" if errors.get(str(key)) else "done"
        if state == "done" and log.state == "processing" and "done" not in job_states:
            # Only a job still waiting shows that the unit has not run. With
            # no job left, it may have: it is not run again unasked.
            state = "pending" if job_states & set(LIVE_JOB_STATES) else "failed"
        unit = env["data.import.unit"].create(
            {"log_id": log.id, "key": key, "rows": unit_rows, "state": state}
        )
        if errors.get(str(key)):
            env.cr.execute(
                "UPDATE data_import_error SET unit_id = %s WHERE id IN %s",
                (unit.id, tuple(errors[str(key)])),
            )
        if unit_jobs:
            env.cr.execute(
                "UPDATE queue_job SET data_import_log_id = %s,"
                " data_import_unit_id = %s WHERE id IN %s",
                (log.id, unit.id, tuple(unit_jobs.ids)),
            )
        if state == "failed":
            unknown |= unit
        if state == "pending":
            # The job there calls a method that is gone, and so cannot even
            # be loaded to be cancelled.
            env.cr.execute(
                "UPDATE queue_job SET state = 'cancelled', date_cancelled = now()"
                " WHERE id IN %s AND state IN %s",
                (tuple(unit_jobs.ids or [0]), LIVE_JOB_STATES),
            )
            waiting |= unit
    for unit in unknown:
        unit._create_errors(
            [
                {
                    "reference": unit.key,
                    "error_message": "Upgrade: no job tells whether this unit "
                    "was imported.",
                }
            ]
        )
    for unit in waiting:
        unit._enqueue()


def migrate(cr, version):
    if not sql.column_exists(cr, "data_import_error", "legacy_unit_key"):
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    cr.execute(
        "SELECT log_id, legacy_unit_key, array_agg(id) FROM data_import_error"
        " WHERE COALESCE(legacy_unit_key, '') != '' GROUP BY 1, 2"
    )
    errors = {}
    for log_id, key, ids in cr.fetchall():
        errors.setdefault(log_id, {})[key] = ids
    # The finalize job of a file is replaced by the closing check, and would
    # close the file over the units queued again below.
    cr.execute(
        "UPDATE queue_job SET state = 'cancelled', date_cancelled = now()"
        " WHERE model_name = 'data.import.log' AND method_name = '_finalize'"
        " AND state IN %s",
        (LIVE_JOB_STATES,),
    )
    jobs = _old_jobs(env)
    _link_parse_jobs(env)
    logs = env["data.import.log"].search(
        [("state", "!=", "pending"), ("file_error", "=", False)]
    )
    for log in logs.filtered(lambda log: not log.unit_ids):
        _rebuild_units(env, log, errors.get(log.id, {}), jobs.get(log.id, {}))
    env.flush_all()
    env.invalidate_all()
    cr.execute("ALTER TABLE data_import_error DROP COLUMN legacy_unit_key")
    cr.execute(
        "ALTER TABLE data_import_log DROP COLUMN IF EXISTS unit_total,"
        " DROP COLUMN IF EXISTS unit_settled, DROP COLUMN IF EXISTS unit_failed"
    )
