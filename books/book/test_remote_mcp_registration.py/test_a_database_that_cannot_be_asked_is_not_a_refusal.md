# too slow

the confirmation page  -> 503 We can't check who you are right now, because the database doesn't answer. Try again in a moment.
an operator's page     -> 503 {"error":"can't check who you are right now, because the database doesn't answer. Try again in a moment."}
/mcp, a named token    -> 503 {"error":"temporarily_unavailable","error_description":"the database doesn't answer; try again in a moment"}
/mcp, once more        -> 503
Retry-After            -> ['5', '5', '5', '5']; asked to sign in: False
the operator approves one: True, and ends them -> 200

# unreachable

the confirmation page  -> 503 We can't check who you are right now, because the database doesn't answer. Try again in a moment.
an operator's page     -> 503 {"error":"can't check who you are right now, because the database doesn't answer. Try again in a moment."}
/mcp, a named token    -> 503 {"error":"temporarily_unavailable","error_description":"the database doesn't answer; try again in a moment"}
/mcp, once more        -> 503
Retry-After            -> ['5', '5', '5', '5']; asked to sign in: False
the operator approves one: True, and ends them -> 200

# a gateway's 502

the confirmation page  -> 503 We can't check who you are right now, because the database doesn't answer. Try again in a moment.
an operator's page     -> 503 {"error":"can't check who you are right now, because the database doesn't answer. Try again in a moment."}
/mcp, a named token    -> 503 {"error":"temporarily_unavailable","error_description":"the database doesn't answer; try again in a moment"}
/mcp, once more        -> 503
Retry-After            -> ['5', '5', '5', '5']; asked to sign in: False
the operator approves one: True, and ends them -> 200

# a broken database

the confirmation page  -> 503 We can't check who you are right now, because the database doesn't answer. Try again in a moment.
an operator's page     -> 503 {"error":"can't check who you are right now, because the database doesn't answer. Try again in a moment."}
/mcp, a named token    -> 503 {"error":"temporarily_unavailable","error_description":"the database doesn't answer; try again in a moment"}
/mcp, once more        -> 503
Retry-After            -> ['5', '5', '5', '5']; asked to sign in: False
the operator approves one: True, and ends them -> 200

# our key is refused

the confirmation page  -> 503 We can't check who you are right now, because the database doesn't answer. Try again in a moment.
an operator's page     -> 503 {"error":"can't check who you are right now, because the database doesn't answer. Try again in a moment."}
/mcp, a named token    -> 503 {"error":"temporarily_unavailable","error_description":"the database doesn't answer; try again in a moment"}
/mcp, once more        -> 503
Retry-After            -> ['5', '5', '5', '5']; asked to sign in: False
the operator approves one: True, and ends them -> 200

# nothing at the address

the confirmation page  -> 503 We can't check who you are right now, because the database doesn't answer. Try again in a moment.
an operator's page     -> 503 {"error":"can't check who you are right now, because the database doesn't answer. Try again in a moment."}
/mcp, a named token    -> 503 {"error":"temporarily_unavailable","error_description":"the database doesn't answer; try again in a moment"}
/mcp, once more        -> 503
Retry-After            -> ['5', '5', '5', '5']; asked to sign in: False
the operator approves one: True, and ends them -> 200
