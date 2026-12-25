# a client registered by an earlier version, with an address not on the list

authorize                 -> 400, redirected: False
refresh its token         -> 401
/mcp with its token       -> 401
claude.ai, same process   -> 200
its record is kept in the file, to look into: True
