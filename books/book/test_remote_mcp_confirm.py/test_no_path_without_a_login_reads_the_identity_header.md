# a request that names the operator in the identity header

  /.well-known/oauth-authorization-server    no login          header not read
  /.well-known/oauth-protected-resource      no login          header not read
  /.well-known/oauth-protected-resource/mcp  no login          header not read
  /authorize                                 behind the login  header not read
  /authorize/confirm                         behind the login  header read
  /mcp                                       no login          header not read
  /register                                  no login          header not read
  /revoke                                    no login          header not read
  /token                                     no login          header not read

# where the code takes the header's name from the settings

  api.py: ['wanted = config.identity_header.lower()']
  other files: []
