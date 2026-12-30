# The instance can't be reached at first: an insert waits and is sent once

answer: {}; waited [5.0, 10.0, 20.0] s; the server got ['/api/v2/data/todos/batch']

# It never comes back: the job gives up in time

error: ConnectionError; waited 255 s in 7 tries

# The budget is the whole job's: twenty requests don't wait twenty times

every request failed; waited 300 s in all

# Two threads waiting out the same outage spend it once

spent 35 s

# A name that doesn't resolve is waited for too

error: ConnectionError; waited 15 s

# Nothing waits outside a job: the app fails at once, as before

error: ConnectionError; waited []

# A request that may have arrived is never repeated

read timed out: ReadTimeout, sent 1 time(s)
Connection aborted.: ConnectionError, sent 1 time(s)
