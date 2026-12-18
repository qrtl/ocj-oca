This module provides the log models for data imports that run unattended, as a
scheduled feed of files rather than a user driving a wizard:

- `data.import.log`, one record per imported file, carrying the file itself,
  the hash of its content, its format, its character encoding and the type of
  import it is.
- `data.import.unit`, one record per unit of a file, carrying its rows and
  what became of it: pending, imported, rejected or failed.
- `data.import.error`, the errors a unit was rejected or failed for.

A file is imported as one job per unit, so that a unit is a transaction: a
rejected unit is isolated instead of costing the rest of the file. A unit is a
row by default, or whatever the consuming module groups together where the
interface is atomic over a document. Each job records the outcome on its unit,
and a scheduled check closes the file once none of its units is pending,
including when a job crashed, or was cancelled and would never have run.

A unit that was rejected or failed can be retried from its record once its file
is closed, for example after the master data it was rejected for is corrected.

Files are read and written in CSV and in Excel, by column position where the
interface defines its layout that way, so that the units that were rejected can
be reported back in the format they arrived in.

It is not useful by itself, and is expected to be used as a dependency of
modules that implement a specific import.
