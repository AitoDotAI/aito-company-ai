# A dry run writes nothing, here or on the board

  says: would file: The daily snapshot failed 30.12.2026 03:26 (last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError)

# The snapshot failed: one ticket

  says: filed <ticket 1>: The daily snapshot failed 30.12.2026 03:26 (last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError)
  <ticket 1> rnd ready, owner None: The daily snapshot failed 30.12.2026 03:26
  | Monitor: timer backup
  | 
  | last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError
  | Last success: 29.12.2026 03:20.
  | 
  | The job's own output is on the machine that runs the timers: journalctl --user -u company-ai-backup. When a run succeeds, a note is added here, and the ticket goes to review unless somebody has it.

# An hour later it still fails: nothing new

  <ticket 1> rnd ready, owner None: The daily snapshot failed 30.12.2026 03:26

# It works again: to review

  says: <ticket 1>: The daily snapshot works again, to review
  <ticket 1> rnd review, owner None: The daily snapshot failed 30.12.2026 03:26

# Nothing more to say

  <ticket 1> rnd review, owner None: The daily snapshot failed 30.12.2026 03:26

# It fails again before anybody reviewed: back to ready

  says: <ticket 1>: The daily snapshot is failing again (last run 30.12.2026 11:14 failed: exit 1, AitoError, HTTP 500), to ready
  <ticket 1> rnd ready, owner None: The daily snapshot failed 30.12.2026 03:26

# The ticket's text at the end

  | Monitor: timer backup
  | 
  | last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError
  | Last success: 29.12.2026 03:20.
  | 
  | The job's own output is on the machine that runs the timers: journalctl --user -u company-ai-backup. When a run succeeds, a note is added here, and the ticket goes to review unless somebody has it.
  | 
  | === HANDOFF === (written by the monitor, 30.12.2026 11:20)
  | CLAIM: the daily snapshot works again.
  | VERIFY: last success 30.12.2026 11:08, in the job's record on that machine.
  | SCOPE: only that a run succeeded; the monitor doesn't know what was fixed.
  | RISK: the cause may still be there and come back.
  | PUSHED: nothing by the monitor.
  | 
  | [monitor, 30.12.2026 11:20] Failing again: last run 30.12.2026 11:14 failed: exit 1, AitoError, HTTP 500
