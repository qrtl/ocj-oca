This module imports files in the background and keeps a log of each, whether
the file arrives unattended, as a scheduled feed, or is uploaded by a user:

- `data.import.profile`, what a kind of file is: its format, its character
  encoding, the layout of its columns, which rows belong together, and the
  import that is run on them.
- `data.import.log`, one record per imported file, carrying the file itself,
  the hash of its content and its import profile.
- `data.import.unit`, one record per unit of a file, carrying its rows and
  what became of it: pending, imported, rejected or failed.
- `data.import.error`, the errors a unit was rejected or failed for.

A file is imported as one job per unit, so that a unit is a transaction: a
rejected unit is isolated instead of costing the rest of the file. A unit is a
row by default, or the rows sharing a value in the unit column of the import
profile, where the interface is atomic over a document. Each job records the outcome on its unit,
and a scheduled check closes the file once none of its units is pending,
including when a job crashed, or was cancelled and would never have run.

A unit that was rejected or failed can be retried from its record once its file
is closed, for example after the master data it was rejected for is corrected.

Files are read and written in CSV and in Excel, by column position where the
interface defines its layout that way, so that the units that were rejected can
be reported back in the format they arrived in.

A user of the Import Files group imports a file by hand from
Data Import > Import a File, choosing its import profile.

It is not useful by itself, and is expected to be used as a dependency of
modules that implement a specific import.
