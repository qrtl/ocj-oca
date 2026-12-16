- The check is made when a move is completed, and when a completed move
  line is edited. The user is only told then, after entering the
  quantities. Hiding buttons from the users a rule would stop is out of
  scope.
- Operations run as superuser are not checked.
- A later change to a value that the domain of a rule reads, other than
  on the move line itself, is not checked again.
