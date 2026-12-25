# a bare call

50 todos of 76, with detail: False
more: Showing 1-50 of 76. Next page: the same call with offset=50. Detail text: detail=True, narrowed or with a small limit.

# following the line it gives reaches every row once, in order

same as the whole list: True, calls: 2
the last page says: Showing 51-76 of 76. Detail text: detail=True, narrowed or with a small limit.

# asking for more

detail=True, limit=1, offset=3: one row True, with detail: True
limit=None, detail=True: 76 of 76, with detail: True, more: Showing 1-76 of 76.
past the end: 0 todos, more: Nothing at offset 10000; 76 in all. Detail text: detail=True, narrowed or with a small limit.
sales (by date): 10 of 10, more: Showing 1-10 of 10. Detail text: detail=True, narrowed or with a small limit.
