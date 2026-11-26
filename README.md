# tiny scheme

A small Scheme-like Lisp implemented in a single Python file, with a standard
library written in the language itself.  It has proper tail calls, non-hygienic
macros, escape continuations, closures, a REPL, and a 60-case test suite.

```
                 .
                / \
               /   \        no dependencies
              /     \       Python 3.10+
             /  ()   \
            /   ||    \
           /    ||     \
```

## Run it

```console
$ python3 lisp.py                    # REPL
$ python3 lisp.py demo.lisp          # guided tour of the language
$ python3 -m unittest -v test_lisp   # 60 tests
```

A taste of the REPL:

```scheme
> (define (make-counter) (let ((n 0)) (lambda () (set! n (+ n 1)) n)))
> (define tick (make-counter))
> (tick)
1
> (tick)
2
> `(a ,(+ 1 2) ,@(map (lambda (x) (* x x)) '(4 5)))
(a 3 16 25)
> (call/cc (lambda (return) (for-each (lambda (x) (when (> x 3) (return x))) '(1 2 9 4))))
9
```

## Layout

| file | what it is |
| --- | --- |
| `lisp.py` | reader, evaluator, printer, builtins, REPL |
| `prelude.lisp` | standard library and macros written in the Lisp |
| `meta.lisp` | a miniature evaluator implemented in the Lisp |
| `queens.lisp` | N-queens search, used by the demo and tests |
| `demo.lisp` | end-to-end tour |
| `test_lisp.py` | `unittest` suite |
| `IMPROVEMENTS.md` | known gaps, honestly listed |

## Language

**Values:** integers, floats, strings, booleans (`#t`, `#f`), symbols, proper
lists, closures, builtins, macros.  Empty list is `'()`, and it is false.

**Special forms:** `quote`, `quasiquote` with `unquote`/`unquote-splicing`,
`if`, `define` (both forms), `set!`, `lambda` (`&rest`, variadic, destructuring
in macro parameters), `begin`, `let` (including named `let`), `let*`, `letrec`,
`cond` (including `=>` and `else`), `case`, `and`, `or`, `when`, `unless`,
`define-macro`.

**Selected builtins:** arithmetic (`+ - * / quotient remainder modulo expt
sqrt gcd lcm ...`), comparisons, predicates, list surgery (`cons car cdr
c[ad]+r list length append reverse list-ref list-tail last take drop iota range
memq memv member assq assv assoc`), higher-order (`map for-each filter foldl
foldr apply sort`), strings and symbols, `display`/`write`/`newline`, `error`,
`catch`, `raise`, `call/cc`, `eval`, `read`, `load`, `gensym`, `void`.

**Prelude:** `compose`, `flatten`, `zip`, `enumerate`, `any?`, `all?`,
`count-if`, `take-while`, `drop-while`, `insertion-sort`, `quicksort`,
`string-repeat`, `string-pad-left`, plus the macros `while`, `dotimes`,
`swap!`, `assert`.

## Implementation notes

**Tail calls.** `Interp.eval` is a loop.  Special forms that evaluate their last
subform in tail position return a `Tail(expr, env)` marker, and applying a
closure rebinds `expr`/`env` and continues the same loop instead of recursing.
So this runs in constant Python stack:

```scheme
(define (count-up n)
  (let loop ((i 0) (acc 0))
    (if (= i n) acc (loop (+ i 1) (+ acc 1)))))
(count-up 200000)   ; => 200000
```

Non-tail recursion is bounded by `sys.setrecursionlimit`; the demo's naive
recursive `fib` is memoized, not deep.

**Macros** are fexprs: arguments arrive as syntax, the expansion is evaluated in
the caller's position.  That is why `(swap! a b)` must use `gensym` for its
temporary.  No hygiene, by design; see `IMPROVEMENTS.md`.

**Continuations** are escape-only.  `call/cc` installs a tag; invoking the
continuation raises a Python exception caught by the same `call/cc`.  This
covers early exit and non-local `return`, not resumable continuations.

**Lists are proper lists** (Python lists).  `(cons 1 2)` is an error rather than
a dotted pair.  In exchange every builtin, the printer and the reader stay
simple and the whole thing fits in one readable file.

**Symbols are interned**, so `eq?` on symbols is identity.  Strings are Python
`str`, which is why `write` quotes them and `display` does not.

## Design rules I followed

- One file for the interpreter, no imports beyond the standard library.
- Errors are loud and carry the most recent call forms.
- The stdlib is written in the language, so it doubles as an integration test.
- Unknown operators in special positions are never guessed silently.
