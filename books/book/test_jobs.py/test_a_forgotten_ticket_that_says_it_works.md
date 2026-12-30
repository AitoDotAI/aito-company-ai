# The ticket

  says: filed <ticket 1>: The daily snapshot failed 30.12.2026 03:26 (last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError)
  <ticket 1> rnd ready, owner None: The daily snapshot failed 30.12.2026 03:26

# It works again

  says: <ticket 1>: The daily snapshot works again, to review
  <ticket 1> rnd review, owner None: The daily snapshot failed 30.12.2026 03:26

# Failing again, and the machine has forgotten the ticket

  says: <ticket 1>: The daily snapshot is failing again (last run 30.12.2026 11:08 failed: exit 1, ConnectionError, NameResolutionError), to ready
  <ticket 1> rnd ready, owner None: The daily snapshot failed 30.12.2026 03:26

# It works again

  says: <ticket 1>: The daily snapshot works again, to review
  <ticket 1> rnd review, owner None: The daily snapshot failed 30.12.2026 03:26
  | Monitor: timer backup
  | 
  | last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError
  | Last success: 29.12.2026 03:20.
  | 
  | The job's own output is on the machine that runs the timers: journalctl --user -u company-ai-backup. When a run succeeds, a note is added here, and the ticket goes to review unless somebody has it.
  | 
  | === HANDOFF === (written by the monitor, 30.12.2026 11:20)
  | CLAIM: the daily snapshot works again.
  | VERIFY: last success 30.12.2026 06:20, in the job's record on that machine.
  | SCOPE: only that a run succeeded; the monitor doesn't know what was fixed.
  | RISK: the cause may still be there and come back.
  | PUSHED: nothing by the monitor.
  | 
  | [monitor, 30.12.2026 11:20] Failing again: last run 30.12.2026 11:08 failed: exit 1, ConnectionError, NameResolutionError
  | 
  | === HANDOFF === (written by the monitor, 30.12.2026 11:20)
  | CLAIM: the daily snapshot works again.
  | VERIFY: last success 30.12.2026 11:14, in the job's record on that machine.
  | SCOPE: only that a run succeeded; the monitor doesn't know what was fixed.
  | RISK: the cause may still be there and come back.
  | PUSHED: nothing by the monitor.
