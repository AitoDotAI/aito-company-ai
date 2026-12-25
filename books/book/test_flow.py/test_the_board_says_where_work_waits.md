# 1. waits for the operator

  120.0 h | Approve the drill | On Saturday? | asks: core-a
  7.0 h | Pick a name | no question written | asks: website

# 2. where work waits

  operator: 2, oldest 120.0 h, ['Approve the drill', 'Pick a name']
  machine: 1, oldest None h, ['Fragile']
  not stated: 1, oldest 24.0 h, ['Blocked, no reason']
  review: 1, oldest 480.0 h, ['Old review']
  unpicked: 1, oldest 24.0 h, ['Nobody on it']

# 3. problems

  {"days": 30, "total": 2, "few": true, "undated": 0, "causes": [{"name": "missed_case", "count": 1}, {"name": "not stated", "count": 1}], "origins": [{"name": "a change of ours", "count": 1}, {"name": "always there", "count": 1}]}

# 4. speed

  {"days": 7, "closed": 1, "medians": [{"status": "ready", "n": 1, "median_hours": 6.0}, {"status": "prog", "n": 1, "median_hours": 24.0}, {"status": "review", "n": 1, "median_hours": 10.0}], "reached": 1, "closed_without_time": 1}

# the day the history is complete, set by hand

  before: None
  after: 2027-01-04
  another area: None
