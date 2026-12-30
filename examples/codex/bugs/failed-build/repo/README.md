# tinybuild

Runs the targets whose inputs changed.

A `Target` has a name, input files, the targets it needs, a version, and an action. The action
gets the inputs' contents and the needed targets' outputs, both as dicts by name, and returns
the target's output.

1. A target runs when something is different from the last time it ran with success: the content
   of any input, the output of any target it needs, or its version. Otherwise it does not run.
2. A target that runs again and gives the same output does not make others run.
3. When a target fails, the targets that need it, also through others, do not run. All other
   targets still do.
4. After that, `build` raises `BuildFailed`. Its `failed` lists the targets whose action failed,
   sorted, without those that were held back.
5. A failed run changes nothing in the state of that target. What succeeded in a failed build
   is kept.
6. `build(names)` looks only at those targets and what they need, and returns the names it ran,
   in order. A missing input file has the content `None`.
7. `state` is plain JSON data, so a caller can save it and pass it to a new `Builder`.

Run the tests with `pytest`.
