during: /mcp   -> 503 {"error":"temporarily_unavailable","error_description":"the database doesn't answer; try again in a moment"}
during: /token -> 503 {"error":"temporarily_unavailable","error_description":"the database doesn't answer; try again in a moment"}; a web page may read it: *
after:  /mcp, /token -> [200, 200]
