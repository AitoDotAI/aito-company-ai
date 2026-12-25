# filters go to Aito's where, so only the matching rows are read

role=lane-a: [True, True]
owner=agent-1: [(True, 'agent-1')]
status=blocked: 1 of 4, all blocked: True
status=prog: 1 of 4, all prog: True
status=ready: 2 of 4, all ready: True
status=finished: refused: unknown status 'finished'; have ['archived', 'blocked', 'done', 'draft', 'monitor', 'on_track', 'prog', 'ready', 'review']

# detail=False: the same rows without the detail text

same ids and order: True
no detail key: True; other keys unchanged: True

# limit and offset slice the ordered list; total counts all matches

ids: True, total: 4 (of 4)
no limit: 4 todos, total 4
