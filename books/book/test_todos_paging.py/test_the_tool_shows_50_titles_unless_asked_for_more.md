# a bare call

50 todos of 76, with detail: False
more: Showing 1-50 of 76. Next page: the same call with offset=50. One ticket's detail: todo_read(todo_id).
the answer starts with: ['total', 'more', 'next_offset']

# following the line it gives reaches every row once, in order

same as the whole list: True, calls: 2
the last page says: Showing 51-76 of 76. One ticket's detail: todo_read(todo_id).

# one ticket's detail, by id: still the right one after another is put ahead of it

its position now holds another ticket: True
todo_read returns the one asked for: True, with its own detail: True
a closed ticket can be read too: done
unknown id: refused: unknown todo_id 'td-none'

# asking for more

detail=True, limit=1, offset=3: one row True, with detail: True
limit=None, detail=True: 76 of 76, with detail: True, more: Showing 1-76 of 76.
past the end: 0 todos, more: Nothing at offset 10000; 76 in all. One ticket's detail: todo_read(todo_id).
sales (by date): 10 of 10, more: Showing 1-10 of 10. One ticket's detail: todo_read(todo_id).
