# the server answers others while one lookup is slow

  /mcp with a connector's token    True
  a refresh                        True
  /mcp with a named token          True

# while the lookup runs, something else ends the token

  the same refresh token used twice at once: ['new tokens', 'refused']
  the same code used twice at once: ['new tokens', 'refused']
  the operator ends the connection: refused
  an answer from before that is remembered: False
  an older answer replaces a newer one: False
