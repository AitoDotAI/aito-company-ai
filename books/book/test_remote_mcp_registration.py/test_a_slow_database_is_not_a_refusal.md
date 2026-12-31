the confirmation page  -> 503 We can't check who you are right now, because the database is slow. Try again in a moment.
an operator's page     -> 503 can't check who you are right now, because the database is slow. Try again in a moment.
/mcp, a named token    -> 500, not 401
the operator ends them -> 200 {'disconnected': 1}
/mcp afterwards        -> 401
