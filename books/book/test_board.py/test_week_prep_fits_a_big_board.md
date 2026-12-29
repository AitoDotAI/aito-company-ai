# 2657 tickets, 10.1 M characters of text

the model is sent less than 320000 characters: True

# what it is told about each area

for_operator: 20 of 25, fields of the first: ['area', 'due_date', 'overdue', 'priority', 'title', 'todo_id']
marketing: 50 of 64, fields of the first: ['action_type', 'area', 'company', 'days_until_due', 'detail', 'due_date', 'linked_id', 'linked_type', 'overdue', 'owner', 'prep_status', 'priority', 'role', 'slot', 'sort_order', 'stakeholder', 'stakeholder_id', 'status', 'title', 'todo_id', 'waiting_for', 'waiting_on', 'window']
operations: 20 of 23, fields of the first: ['area', 'due_date', 'overdue', 'priority', 'title', 'todo_id']
rnd: 20 of 2477, fields of the first: ['area', 'due_date', 'overdue', 'priority', 'title', 'todo_id']
sales: 10 of 10, fields of the first: ['action_type', 'area', 'company', 'days_until_due', 'detail', 'due_date', 'linked_id', 'linked_type', 'overdue', 'owner', 'prep_status', 'priority', 'role', 'slot', 'sort_order', 'stakeholder', 'stakeholder_id', 'status', 'title', 'todo_id', 'waiting_for', 'waiting_on', 'window']

# rnd: by priority, then due date, then the oldest

p1 sd004 pg_infer extension
p1 sd008 Rep2 stabilization
p1 sd018 Predictive-DB benchmark

# for the operator, from every area: overdue or [AR], and not in a list above

marketing p3 due 2026-06-15 | Ship the oss-tool post
operations p5 due 2026-06-01 | an overdue report
rnd p5 due None | [AR] question 0
rnd p5 due None | [AR] question 1

# the draft names what was left out, whatever the model wrote

COMPOSED (fake)

Not shown to the writer:
- marketing: 14 of 64 tickets
- operations: 3 of 23 tickets
- rnd: 2457 of 2477 tickets
- for_operator: 5 of 25 tickets
