# filed

found_by review, caused_by the ticket: True, cause None

# other ways to name the change

  unknown: ok
  original: ok
  aito-core#2149: ok
  AitoDotAI/aito-core#2149: ok

# the cause, at closing

cause missed_case, closed_as done

# refused

  found_by without caused_by: refused: found_by needs caused_by: a ticket id, repo#number, original or unknown
  a cause on a ticket that isn't a problem: refused: caused_by and cause belong to a problem ticket: set found_by, one of test, review, full_gate, our_cloud, customer
  caused_by a ticket that doesn't exist: refused: caused_by must be an existing ticket id, repo#number, original or unknown, got 'td-none'
  caused_by free text: refused: caused_by must be an existing ticket id, repo#number, original or unknown, got 'the big refactoring'
  an unknown finder: refused: unknown found_by 'luck'; use one of test, review, full_gate, our_cloud, customer
  an unknown cause: refused: unknown cause 'performance'; use one of missed_case, side_effect, not_tested_at_scale, fragile_test, config_or_deploy, dependency, unknown
