# what the system fills in

ready, nobody on it: ('unpicked', None); ready with an owner: (None, None)
in review: ('review', None)

# one word from the agent, which wins over the system's

in review and waiting for the operator: ('operator', None)
with the question: ('operator', 'Tuesday or Thursday?')
counted once: {'operator': 1, 'unpicked': 1}

# two reasons need to say on what

other_ticket: True
condition: ('condition', '2027-01-26')
a new reason drops the old text: ('machine', None)

# refused

  an unknown word: refused: unknown waiting_for 'coffee'; use one of operator, condition, other_ticket, other_lane, test_run, machine, unknown
  a word only the system sets: refused: waiting_for 'unpicked' is worked out by the system, not set; use one of operator, condition, other_ticket, other_lane, test_run, machine, unknown
  condition without its date or event: refused: waiting_for 'condition' needs waiting_on: a date or an event
  other_ticket that doesn't exist: refused: waiting_on must be another existing ticket, got 'td-none'
  other_ticket pointing at itself: refused: waiting_on must be another existing ticket, got '<id>'
  closed_as by hand: refused: not editable: ['closed_as']; allowed ['action_type', 'area', 'cause', 'caused_by', 'detail', 'due_date', 'found_by', 'linked_id', 'linked_type', 'owner', 'prep_status', 'priority', 'role', 'slot', 'stakeholder_id', 'status', 'title', 'waiting_for', 'waiting_on', 'window']
  cleared with "": stored as null: True
  waiting_on with no reason: refused: waiting_on needs waiting_for

# a status change clears it

after ready -> prog: (None, None)
set in the same call: ('machine', None)
the same status again keeps it: ('machine', None)

# the change log has both ends of every wait

  None -> machine
  None -> other_ticket
  None -> test_run
  condition -> machine
  machine -> None
  other_ticket -> condition
  test_run -> None
