# conf

Reads and writes simple settings files: `loads(text) -> dict[str, str]`, `dumps(settings) -> str`.

1. Each line is `key = value`. Lines end with `\n` or `\r\n`, and with nothing else.
2. A key is made of letters, digits, `_`, `.` and `-`. If a key comes twice, the last one wins.
3. `#` starts a comment, except inside quotes. Blank lines are ignored.
4. A plain value is trimmed. A backslash in it is an ordinary character.
5. A value that starts with `"` ends at the next `"` that isn't escaped. Only a comment may
   follow. Inside quotes, `\"`, `\\`, `\n` and `\t` are the only escapes.
6. Anything else is a `ConfError` with the line's number in `line`.
7. `loads(dumps(settings)) == settings` for any values, whatever characters they hold.
8. `dumps` writes a value plain when it can be read back plain, and in quotes only when needed.

Run the tests with `pytest`.
