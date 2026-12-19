A module implementing an import adds its code to the import profiles, and
implements what importing one unit means.

Add the code to `code` of `data.import.profile`:

    code = fields.Selection(selection_add=[("my_feed", "My Feed")])

Create an import profile under Data Import > Data Import Settings > Import
Profiles, or ship one as data, with that code, the format and encoding of its
files, the names of their columns where they are read by position, and the
unit column where rows have to be imported together.

The columns of an import profile name the values of a row, give each its type
(text, integer, decimal, date, date and time) and say whether it is required.
A unit with a value its column does not allow is rejected before its import
is called, and the import receives the values converted: `int`, `float`,
`date`, `datetime` (as the file gives it, with no time zone applied), and
`None` where a typed column is empty. Columns without a header are read by
position; with a header on each, they are found by it, and a file that lacks
one is refused.

Users then import a file from Data Import > Import a File. To take a file in
from code, hand its name and content to the import profile:

    log = profile._take_in("feed.csv", content)

It returns no log when the same file of that profile was imported in full
already. Until then the same content may be logged more than once, as a sender
may resend a file to correct some of its units. Recognizing a unit that was already imported is up
to the module implementing the import; the hash is there to help it.

Schedule the parsing of the file:

    log._enqueue_parse()

The file is read in the same way whichever format it is in and split into
units by `_group_rows`. Each unit is recorded with its rows, and one job is
scheduled per unit. Every row is a unit, or the rows sharing a value in the
unit column of the import profile; override `_group_rows` to return
`{key: rows}` when they have to be grouped another way.

Implement `_import_unit_<code>` on `data.import.log`, here
`_import_unit_my_feed(unit_key, rows)`. It is called once per unit, in its own
job and its own transaction:

- return an empty list when the unit is imported;
- return a list of values for `data.import.error` when the unit is rejected.
  What it changed before returning them is kept, so undo it in a savepoint
  where a unit has to be imported whole;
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
They create no log directly: a file comes in through an import profile.

The Import Files group adds the upload of a file. An uploaded file is imported
with the rights of a scheduled import, not those of the user, so give the group
only to users who may make every change the import profiles can make.
