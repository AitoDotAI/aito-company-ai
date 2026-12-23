# Who a request is, by header and configuration

  Easy Auth header, default config                 -> operator
  no header, localhost Aito, no dev flag           -> None
  no header, localhost Aito, dev flag              -> operator
  no header, remote Aito, dev flag                 -> None
  oauth2-proxy header, configured                  -> operator
  Easy Auth header forged, proxy header configured -> None
  configured header empty, forged other header     -> None
