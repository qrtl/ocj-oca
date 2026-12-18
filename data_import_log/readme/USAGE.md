A module implementing an import adds its type, creates a log for the file it
took in, and implements what importing one unit of that type means.

Add the type to `import_type` of `data.import.log`:

    import_type = fields.Selection(selection_add=[("my_feed", "My Feed")])

Create the log with the file attached, the hash of its content and its type:

    log = env["data.import.log"].create({
        "attachment_id": attachment.id,
        "content_hash": env["data.import.log"]._content_hash(content),
        "file_format": "csv",
        "encoding": "cp932",
        "import_type": "my_feed",
    })

The same content may be logged more than once, as a sender may resend a file to
correct some of its units. Recognizing a unit that was already imported is up
to the module implementing the import; the hash is there to help it.

Schedule the parsing of the file:

    log._enqueue_parse()

The file is read in the same way whichever format it is in and split into
units by `_group_rows`. Each unit is recorded with its rows, and one job is
scheduled per unit. Every row is a unit by default; override `_group_rows` to
return `{key: rows}` when rows have to be imported together.

Implement `_import_unit_<import type>` on `data.import.log`, here
`_import_unit_my_feed(unit_key, rows)`. It is called once per unit, in its own
job and its own transaction:

- return an empty list when the unit is imported;
- return a list of values for `data.import.error` when the unit is rejected;
- raise `RetryableJobError` when the failure is transient and the unit should
  be attempted again.

Anything else raised is a crash: the transaction is rolled back and the unit is
recorded as failed with its traceback.

The "Data Import Log: close finished imports" scheduled action closes a file
once none of its units is pending. The unit jobs trigger it, so keep it active.
It also gives up, as failed, a unit whose job was cancelled or deleted and that
was left pending for an hour.

The units that were not imported are written back from their records, as a file
of the format the source arrived in. A job requeued from the Job Queue does
nothing for a unit that already has an outcome: use Retry on the unit, which is
offered once its file is closed.

Two hooks are called when the file is closed:

- `_finalize_file`, to dispose of the source file, extended by the module that
  knows where the file is stored;
- `_notify_outcome`, called when the import did not fully succeed, which posts
  a summary on the log by default.

Logs and their files are visible to the members of the Data Import Log group
and to administrators; add the users who follow the imports to that group.
