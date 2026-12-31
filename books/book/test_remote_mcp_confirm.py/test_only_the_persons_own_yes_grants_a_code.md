# no code without the button

  /authorize itself                              -> 302, code: False
  opening the page                               -> 200, code: False
  opening it again                               -> 200, code: False
  not signed in                                  -> 403, code: False
  signed in, not a user of the app               -> 403, code: False

# the button, pressed wrongly

  without the form token                         -> 403, code: False
  from another site                              -> 403, code: False
  an unknown answer                              -> 400, code: False
  with another person's form                     -> 403, code: False
  same person, another browser                   -> 400, code: False
  the page in another browser                    -> 400, code: False
  signed in, not a user of the app               -> 403, code: False
  that attempt was recorded as an approval: False

# the button, pressed by the person

  approval can't be recorded                     -> error (no change log), nothing granted
  connect                                        -> 303, code: True
  sent to https://claude.ai/api/mcp/auth_callback, state ['their-state']
  pressed a second time                          -> 400, code: False

# cancel

  cancel                                         -> 303, code: False
  told the client: {'error': ['access_denied'], 'state': ['their-state']}; recorded as approved: False
  the page after cancel                          -> 400, code: False
