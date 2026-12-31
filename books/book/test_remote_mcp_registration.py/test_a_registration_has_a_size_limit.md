# registering

  (an ordinary one is 209 bytes)
  an ordinary one                              -> 201, state file written: True
  a name of 200 characters                     -> 201, state file written: True
  a name of 201 characters                     -> 400, state file written: False
      {"error": "invalid_client_metadata", "error_description": "client_name is longer than 200 characters"}
  10 addresses                                 -> 201, state file written: True
  11 addresses                                 -> 400, state file written: False
      {"error": "invalid_client_metadata", "error_description": "at most 10 redirect_uris are accepted"}
  over 8 KB                                    -> 413, state file written: False
      {"error": "invalid_client_metadata", "error_description": "a registration is at most 8192 bytes"}
  over 8 KB, its length not announced          -> 413, state file written: False
      {"error": "invalid_client_metadata", "error_description": "a registration is at most 8192 bytes"}
  over 8 KB, with a false length               -> 413, state file written: False
      {"error": "invalid_client_metadata", "error_description": "a registration is at most 8192 bytes"}
