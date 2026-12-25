rnd: 18 rows, one read is over the limit: True
sales: 36 rows, one read is over the limit: True

# rnd through a client that refuses any answer over about two rows

same todos, same order as the unlimited read: True (4 todos)

# the calendar lens and the Now lens through the same client

sales calendar: 10 todos, matches unlimited: True
refused reads (limit, offset): [(500, 0), (250, 0), (125, 0), (62, 0), (31, 0), (15, 0), (7, 0)]
served reads (limit, offset): [(3, 0), (3, 3), (3, 6), (3, 9)]
now: True
