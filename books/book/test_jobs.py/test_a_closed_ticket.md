# archived: the ticket

  says: filed <ticket 1>: The daily snapshot failed 30.12.2026 03:26 (last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError)
  <ticket 1> rnd ready, owner None: The daily snapshot failed 30.12.2026 03:26

# archived: closed while the job fails: quiet

  <ticket 1> rnd archived, owner None: The daily snapshot failed 30.12.2026 03:26

# archived: the next run fails too

  <ticket 1> rnd archived, owner None: The daily snapshot failed 30.12.2026 03:26

# archived: it worked in between, then failed anew

  says: filed <ticket 2>: The daily snapshot failed 31.12.2026 03:14 (last run 31.12.2026 03:14 failed: exit 1, ConnectionError, NameResolutionError)
  <ticket 1> rnd archived, owner None: The daily snapshot failed 30.12.2026 03:26
  <ticket 2> rnd ready, owner None: The daily snapshot failed 31.12.2026 03:14

# done: the ticket

  says: filed <ticket 1>: The daily snapshot failed 30.12.2026 03:26 (last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError)
  <ticket 1> rnd ready, owner None: The daily snapshot failed 30.12.2026 03:26

# done: closed while the job fails: quiet

  <ticket 1> rnd done, owner None: The daily snapshot failed 30.12.2026 03:26

# done: the next run fails too

  says: filed <ticket 2>: The daily snapshot failed 31.12.2026 03:14 (last run 31.12.2026 03:14 failed: exit 1, ConnectionError, NameResolutionError)
  <ticket 1> rnd done, owner None: The daily snapshot failed 30.12.2026 03:26
  <ticket 2> rnd ready, owner None: The daily snapshot failed 31.12.2026 03:14
