works    daily, worked last night: last success 30.12.2026 03:26
failing  daily, failed last night: last run 30.12.2026 03:26 failed: exit 1, ConnectionError, NameResolutionError
works    daily, rerun by hand since: last success 30.12.2026 10:26
unknown  daily, failed and being rerun now: last run 30.12.2026 03:20 failed: exit 1, ConnectionError, NameResolutionError
failing  daily, didn't run (laptop off): no success since 29.12.2026 03:20
failing  daily, was killed: last run 30.12.2026 03:20 failed: started and never finished
works    daily, running now: last success 29.12.2026 11:20
unknown  hourly, one miss: last run 30.12.2026 11:02 failed: exit 1, ConnectionError, NameResolutionError
failing  hourly, four hours without a success: last run 30.12.2026 11:02 failed: exit 1, ConnectionError, NameResolutionError
failing  hourly, killed on every run: last run 30.12.2026 10:02 failed: started and never finished
works    weekly, worked five days ago: last success 25.12.2026 11:20
failing  weekly, missed: no success since 22.12.2026 23:20
failing  weekly, never recorded, watched for 30 days: no run recorded since 30.11.2026 11:20
unknown  off-box copy, never used here: no run recorded since 30.11.2026 11:20

# Watching started an hour ago: a job is given its normal time first

unknown: no run recorded since 30.12.2026 10:20

# The last success is known from its own file when the log has lost it

failing: last success 2026-12-17 23:20:00+02:00

# The laptop slept for nine hours: a missing run isn't judged yet, a failed one is

unknown  compact: last success 30.12.2026 02:02
unknown  backup: last success 29.12.2026 03:20
unknown  backup: last success 29.12.2026 03:20
failing  backup: last run 30.12.2026 11:14 failed: exit 1, ConnectionError, NameResolutionError

# Damaged lines are named, and the good ones still count

works: ["unreadable line 'yesterday it was fine'", "unreadable line '2026-12-30T10:00:00\\tok\\t'", "unreadable last success 'soon'"]
