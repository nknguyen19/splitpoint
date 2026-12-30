# editcore

The text of an editor, with named marks and undo.

1. `replace(start, end, text)` is the only way the text changes. `replace_all(old, new)` changes
   every match from left to right, matches don't overlap, and returns how many there were. It is
   one undo step.
2. When text changes, a mark before `start` stays. A mark at `end` or later moves with the text
   after it. Any other mark goes to `start`.
3. `undo()` takes back the last step: the text and the marks are exactly as they were before it.
   `redo()` puts back exactly what the step had made.
4. A mark that was placed with `set_mark` after the step was made is not taken back. It moves
   with the text by rule 2, as for any other change. The same goes for `redo()` and a mark
   placed after the undo.
5. All changes inside `with buffer.group():` are one step. Groups can be nested; only the
   outermost one counts.
6. If an error leaves the outermost group, its changes are taken back as by `undo()`, and it
   leaves no step to undo or redo.
7. A new change drops the steps that could be redone. A group with no change does nothing.

`undo()` and `redo()` return False when there is nothing to do. `editcore/changes.py` is one
change, `editcore/buffer.py` is the text. Run the tests with `pytest`.
