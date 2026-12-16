Go to *Inventory \> Configuration \> Warehouse Management \> Stock Move
Security Rules*, as a user with the *Administration / Settings* access
right, and create a rule:

- **Source Locations** and **Destination Locations**: the rule applies to
  the move lines between these locations, the locations under them
  included. An empty field means any location.
- **Domain**: a further condition on the move lines, for example
  *Destination Location Type = Inventory Loss*. An exception to the rule
  is written here as well, for example *Move \> Purchase Order Line is
  not set*.
- **Allowed Groups**: the groups whose users can complete the move lines
  the rule applies to.

No rule is created at installation.
