# a path inside the build is served; one that leaves it is a 404

  the app                        -> 200 INDEX
  a client-side route            -> 200 INDEX
  a file in the build            -> 200 LOGO
  the parent folder              -> 404 {"error":"not found"}
  the parent, slash encoded      -> 404 {"error":"not found"}
  via the assets folder          -> 404 {"detail":"Not Found"}
  an absolute path, encoded      -> 404 {"error":"not found"}
  an absolute path, two slashes  -> 404 {"error":"not found"}
  a link pointing out            -> 404 {"error":"not found"}
  a null byte                    -> 404 {"error":"not found"}
  a backslash                    -> 200 INDEX
