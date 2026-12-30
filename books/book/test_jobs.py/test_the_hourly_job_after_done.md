# The next run works. First the ticket

  says: filed <ticket 1>: The hourly compaction failed 30.12.2026 11:02 (last run 30.12.2026 11:02 failed: exit 1, ConnectionError, NameResolutionError)
  <ticket 1> rnd ready, owner None: The hourly compaction failed 30.12.2026 11:02

# Failed once more, minutes after it was closed: no new ticket yet

  <ticket 1> rnd done, owner None: The hourly compaction failed 30.12.2026 11:02

# The next run works

  <ticket 1> rnd done, owner None: The hourly compaction failed 30.12.2026 11:02

# The next run fails. First the ticket

  says: filed <ticket 1>: The hourly compaction failed 30.12.2026 11:02 (last run 30.12.2026 11:02 failed: exit 1, ConnectionError, NameResolutionError)
  <ticket 1> rnd ready, owner None: The hourly compaction failed 30.12.2026 11:02

# Failed once more, minutes after it was closed: no new ticket yet

  <ticket 1> rnd done, owner None: The hourly compaction failed 30.12.2026 11:02

# The next run fails

  says: filed <ticket 2>: The hourly compaction failed 30.12.2026 12:02 (last run 30.12.2026 12:02 failed: exit 1, ConnectionError, NameResolutionError)
  <ticket 1> rnd done, owner None: The hourly compaction failed 30.12.2026 11:02
  <ticket 2> rnd ready, owner None: The hourly compaction failed 30.12.2026 12:02
