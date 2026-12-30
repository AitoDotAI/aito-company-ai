# The ticket

  says: filed <ticket 1>: The daily snapshot failed 30.12.2026 03:26 (last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError)
  <ticket 1> rnd ready, owner None: The daily snapshot failed 30.12.2026 03:26

# Claimed between the check's read and its write: a note, no move

  says: <ticket 1>: The daily snapshot works again, note only
  <ticket 1> rnd ready, owner core-a: The daily snapshot failed 30.12.2026 03:26
  | [monitor, 30.12.2026 11:20] The job works again: last success 30.12.2026 11:08. The status is left as it was.

# The note was written, but the machine stopped before it remembered


# No second note

  says: <ticket 1>: already noted for backup
  <ticket 1> rnd ready, owner core-a: The daily snapshot failed 30.12.2026 03:26
