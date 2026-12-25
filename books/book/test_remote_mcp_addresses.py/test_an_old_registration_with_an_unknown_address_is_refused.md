# a client registered by an earlier version, with an address not on the list

authorize                 -> 400, redirected: False
refresh its token         -> 401
/mcp with its token       -> 401
claude.ai, same process   -> 200
its record is kept in the file, to look into: True

# what the start-up log lists

  client REFUSED: https://other.example/callback; registered 2026-09-21; unexpired refresh tokens 1; last token <today>
  client accepted: https://claude.ai/api/mcp/auth_callback; registered <today>; unexpired refresh tokens 1; last token <today>
