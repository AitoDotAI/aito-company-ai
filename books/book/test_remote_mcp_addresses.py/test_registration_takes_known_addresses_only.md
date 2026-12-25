# registering with an address

  claude.ai                    -> 201 
  claude.com (not documented)  -> 400 invalid_redirect_uri
  Claude Code, loopback        -> 201 
  loopback by number           -> 201 
  loopback, another path       -> 400 invalid_redirect_uri
  another site                 -> 400 invalid_redirect_uri
  known and unknown together   -> 400 invalid_redirect_uri
  claude.ai, another path      -> 400 invalid_redirect_uri
  claude.ai with a query       -> 400 invalid_redirect_uri
  claude.ai over http          -> 400 invalid_redirect_uri
  claude.ai as a subdomain     -> 400 invalid_redirect_uri
  claude.ai as a user name     -> 400 invalid_redirect_uri
  localhost as a user name     -> 400 invalid_redirect_uri
  localhost as a subdomain     -> 400 invalid_redirect_uri
  an app link                  -> 400 invalid_redirect_uri
