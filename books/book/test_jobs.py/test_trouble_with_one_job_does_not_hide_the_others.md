# A damaged record, ticket file and start time; the last job is really failing

  says: filed <ticket 1>: The Sunday week plan failed 28.12.2026 16:20 (last run 28.12.2026 16:20 failed: exit 1, LLMError, HTTP 400)
  problem: watching-since: not a time: 'long ago'
  problem: backup: unreadable line 'half a li\x00ne'
  problem: compact: its ticket file can't be read, looking on the board instead: '{not json'
  <ticket 1> rnd ready, owner None: The Sunday week plan failed 28.12.2026 16:20

# The next check: reported once, and kept aside

  <ticket 1> rnd ready, owner None: The Sunday week plan failed 28.12.2026 16:20
  backup.log.bad: 'half a li\x00ne\n'
  compact.ticket.bad: '{not json\n'
  watching-since.bad: 'long ago\n'

# One good line and two damaged ones


# A dry run leaves them

  problem: backup: unreadable line 'yesterday it was fine'
  problem: backup: unreadable line '2026-12-30T10:00:00\tok\t'
  problem: backup.ok: not a time: 'soon'
  <ticket 1> rnd ready, owner None: The Sunday week plan failed 28.12.2026 16:20

# The good line still counts: no ticket

  problem: backup: unreadable line 'yesterday it was fine'
  problem: backup: unreadable line '2026-12-30T10:00:00\tok\t'
  problem: backup.ok: not a time: 'soon'
  <ticket 1> rnd ready, owner None: The Sunday week plan failed 28.12.2026 16:20
  the record keeps the good line only: True

# A damaged line that can't be moved aside


# Its good lines still count

  says: filed <ticket 2>: The Saturday week prep failed 26.12.2026 17:20 (last run 26.12.2026 17:20 failed: exit 1, ConnectionError, NameResolutionError)
  problem: week-prep: unreadable line 'half a line'
  problem: week-prep.log: couldn't move it aside: IsADirectoryError: [Errno 21] Is a directory: '<dir>/week-prep.log.bad'
  <ticket 1> rnd ready, owner None: The Sunday week plan failed 28.12.2026 16:20
  <ticket 2> rnd ready, owner None: The Saturday week prep failed 26.12.2026 17:20

# A file the check can't open


# It is a problem, and the failing web pull is still found

  says: filed <ticket 3>: The daily web pull failed 30.12.2026 03:26 (last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError)
  problem: last-check: IsADirectoryError: [Errno 21] Is a directory: '<dir>/last-check'
  <ticket 1> rnd ready, owner None: The Sunday week plan failed 28.12.2026 16:20
  <ticket 2> rnd ready, owner None: The Saturday week prep failed 26.12.2026 17:20
  <ticket 3> rnd ready, owner None: The daily web pull failed 30.12.2026 03:26

# The board can't be written for one job


# The snapshot's ticket fails, the web pull's is filed

  says: filed <ticket 1>: The daily web pull failed 30.12.2026 03:26 (last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError)
  problem: backup: AitoError: POST /x -> 500: no
  <ticket 1> rnd ready, owner None: The daily web pull failed 30.12.2026 03:26

# The next check files it

  says: filed <ticket 2>: The daily snapshot failed 30.12.2026 03:26 (last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError)
  <ticket 1> rnd ready, owner None: The daily web pull failed 30.12.2026 03:26
  <ticket 2> rnd ready, owner None: The daily snapshot failed 30.12.2026 03:26

# Two open tickets for one job, and a machine that remembers neither


# It takes the older one and files no third

  says: <ticket 1> is already open for backup
  <ticket 1> operations ready, owner None: The first
  <ticket 2> rnd ready, owner None: The second
