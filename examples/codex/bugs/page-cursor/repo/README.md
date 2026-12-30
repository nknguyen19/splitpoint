# feed

Pages through rows: `page(rows, order, limit, cursor=None) -> Page(rows, next, prev)`.

1. `order` is a list of `(field, "asc" or "desc")`. Rows that are equal on all of them are
   sorted by `id`, always ascending.
2. A field that is missing or `None` comes last, for `asc` and for `desc`.
3. `next` is the cursor of the following page, or None when no row follows. `prev` is the cursor
   of the page before, or None when no row comes before. A `prev` page is the `limit` rows right
   before, in the normal order.
4. Going through all pages by `next` shows every row once. So does going back by `prev`.
5. A cursor marks a place between rows, not a page number. If rows are added or deleted
   meanwhile, also the row next to the cursor, rows that stay are still shown once.
6. A cursor is a string without spaces. `rows` can be in any order and is not changed.

`feed/order.py` sorts, `feed/cursor.py` packs cursors, `feed/pages.py` cuts pages. Run the tests
with `pytest`.
