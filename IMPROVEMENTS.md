# Improvements

Non-critical shortcomings found while building the interpreter.  Ordered by how
much they would improve the thing, not by how hard they are.

## Language features that are missing

1. **No dotted pairs.** `(cons 1 2)` is an error.  Supporting improper lists
   would let the reader/printer/builtins share the same Pair abstraction as
   proper lists; today they are Python lists, which is fast but limits what can
   be expressed (no alists with dotted values, no tree nodes).
2. **No vectors or hash tables.**  Alists are the only map structure; fine for
   demos, quadratic for real workloads.
3. **No `syntax-rules`.**  Macros are intentionally non-hygienic fexprs.  A
   hygienic pattern-based macro system is the single biggest language gap.
4. **Escape-only continuations.**  No resumable continuations, no generators
   built on them, no `dynamic-wind`.
5. **No records/structs, no ports, no `guard`/condition hierarchy.**  `catch`
   stringifies errors, so handlers cannot inspect the condition object.
6. **Exact rationals absent.**  `/` returns an integer when exact, else a float;
   Scheme's exact/inexact tower is not modeled.

## Correctness / robustness

7. **Deep non-tail recursion** is limited by the Python stack.  Tail calls are
   fine, but a non-tail recursive walk of a 50k-element list dies with
   `RecursionError`.  A CEK-style explicit stack would remove the limit.
8. **Call context is a ring buffer**, not a real stack: it records the last 64
   applications and cannot show source positions.  Errors do not carry line and
   column numbers; the reader discards them.
9. **`load` has no cycle detection**, so mutually loading files loop forever.
10. **The REPL decides "form is incomplete" by matching error text**
    (`unexpected end`, `missing closing`).  A dedicated "need more input"
    exception from the reader would be less fragile.
11. **`parse_atom` accepts `+5` and `-0` via `int()`, but the reader has no
    `#\char` literal, no `#(...)` vectors, no block comments, and no escaped
    symbol syntax (`|...|`).**
12. **`sort` recursion is Python-side**, so sorting a very long list can hit the
    recursion limit even though the Lisp itself would not.

## Performance

13. **Tree-walking `eval`** is roughly 10x slower than equivalent Python.
    Bytecode compilation or a small closure-compiler pass would help; measured
    cost is ~4 µs per trivial call.
14. **Environments are chained dicts.**  Each closure call allocates a new dict;
    flat closure conversion or slot-indexed frames would cut allocation.
15. **The call ring buffer appends a formatted string on every user procedure
    call**, which is pure overhead on hot loops.  It should be gated behind a
    debug flag.

## Code quality

16. `install_builtins` is a ~700-line function.  Splitting it into
    `builtins/arithmetic.py`-style groups would make navigation easier, at the
    cost of losing the single-file property that makes the project easy to run.
17. `_lcm` uses a conditional expression whose precedence is easy to misread;
    it deserves an explicit `if` and a comment.
18. `Builtin.needs_interp` is inferred from `co_argcount` at construction time.
    A boolean argument to the constructor would be explicit and immune to
    signature drift.
19. The reader and printer are inversely named (`read` returns all forms,
    `read_one` one form) — reasonable, but the docstrings should be the first
    place a newcomer looks, and they are not in the README.
