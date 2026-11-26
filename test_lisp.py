"""Unit tests for the tiny Scheme.

Run: python3 -m unittest -v test_lisp
"""

import io
import os
import unittest

import lisp


HERE = os.path.dirname(os.path.abspath(__file__))


class Base(unittest.TestCase):
    def setUp(self):
        self.out = io.StringIO()
        self.interp = lisp.Interp(out=self.out.write)
        self.interp.load(os.path.join(HERE, "prelude.lisp"))

    def ev(self, source):
        return self.interp.run(source)

    def ev_str(self, source):
        return lisp.write_str(self.ev(source))

    def assertError(self, source, needle):
        with self.assertRaises(lisp.LispError) as caught:
            self.ev(source)
        self.assertIn(needle, str(caught.exception))


class TestReader(Base):
    def test_atoms(self):
        self.assertEqual(self.ev("42"), 42)
        self.assertEqual(self.ev("-3"), -3)
        self.assertAlmostEqual(self.ev("1.5"), 1.5)
        self.assertEqual(self.ev("#t"), True)
        self.assertEqual(self.ev("#f"), False)
        self.assertEqual(self.ev('#x1f'), 31)
        self.assertEqual(self.ev('#b101'), 5)
        self.assertEqual(lisp.write_str(self.ev("'hello")), "hello")

    def test_lists_and_nesting(self):
        self.assertEqual(self.ev_str("'(1 2 3)"), "(1 2 3)")
        self.assertEqual(self.ev_str("'(1 (2 (3)))"), "(1 (2 (3)))")
        self.assertEqual(self.ev_str("'()"), "()")

    def test_brackets_are_parens(self):
        self.assertEqual(self.ev_str("[+ 1 2]"), "3")

    def test_strings(self):
        self.assertEqual(self.ev('"hi"'), "hi")
        self.assertEqual(self.ev('"a\\nb"'), "a\nb")
        self.assertEqual(self.ev('"quote: \\""'), 'quote: "')
        self.assertEqual(self.ev_str('"hi"'), '"hi"')

    def test_comments(self):
        self.assertEqual(self.ev("; nada\n(+ 1 1) ; tail\n"), 2)

    def test_quote_sugar(self):
        self.assertEqual(self.ev_str("''a"), "(quote a)")
        self.assertEqual(self.ev_str("'(1 'a)"), "(1 (quote a))")

    def test_reader_errors(self):
        with self.assertRaises(lisp.LispError):
            lisp.read("(1 2")
        with self.assertRaises(lisp.LispError):
            lisp.read(")")
        with self.assertRaises(lisp.LispError):
            lisp.read('"unterminated')

    def test_read_one_roundtrip(self):
        self.assertEqual(lisp.write_str(lisp.read_one("(a (b c))")), "(a (b c))")


class TestArithmetic(Base):
    def test_basic(self):
        self.assertEqual(self.ev("(+ 1 2 3)"), 6)
        self.assertEqual(self.ev("(*)"), 1)
        self.assertEqual(self.ev("(+ )"), 0)
        self.assertEqual(self.ev("(- 5)"), -5)
        self.assertEqual(self.ev("(- 10 1 2)"), 7)
        self.assertEqual(self.ev("(* 2 3 4)"), 24)

    def test_division_is_exact_when_possible(self):
        self.assertEqual(self.ev("(/ 8 2)"), 4)
        self.assertEqual(self.ev("(/ 7 2)"), 3.5)
        self.assertEqual(self.ev("(/ 4)"), 0.25)

    def test_integer_division_family(self):
        self.assertEqual(self.ev("(quotient 7 2)"), 3)
        self.assertEqual(self.ev("(quotient -7 2)"), -3)
        self.assertEqual(self.ev("(remainder -7 2)"), -1)
        self.assertEqual(self.ev("(modulo -7 2)"), 1)

    def test_comparisons_chain(self):
        self.assertEqual(self.ev("(= 2 2 2)"), True)
        self.assertEqual(self.ev("(< 1 2 3)"), True)
        self.assertEqual(self.ev("(< 1 3 2)"), False)
        self.assertEqual(self.ev("(>= 3 3 2)"), True)
        self.assertEqual(self.ev("(= 1 2)"), False)

    def test_math(self):
        self.assertEqual(self.ev("(abs -4)"), 4)
        self.assertEqual(self.ev("(min 3 1 2)"), 1)
        self.assertEqual(self.ev("(max 3 1 2)"), 3)
        self.assertEqual(self.ev("(gcd 12 18)"), 6)
        self.assertEqual(self.ev("(lcm 4 6)"), 12)
        self.assertEqual(self.ev("(expt 2 10)"), 1024)
        self.assertEqual(self.ev("(sqrt 144)"), 12)
        self.assertEqual(self.ev("(floor 2.7)"), 2)
        self.assertEqual(self.ev("(ceiling 2.1)"), 3)
        self.assertEqual(self.ev("(round 2.5)"), 2)

    def test_division_by_zero(self):
        self.assertError("(/ 1 0)", "division by zero")
        self.assertError("(quotient 1 0)", "division by zero")

    def test_type_errors_are_loud(self):
        self.assertError('(+ 1 "x")', "expected a number")


class TestCoreForms(Base):
    def test_define_and_lambda(self):
        self.assertEqual(self.ev("(define (square x) (* x x)) (square 7)"), 49)
        self.assertEqual(self.ev("(define f (lambda (x y) (+ x y))) (f 1 2)"), 3)
        self.assertEqual(self.ev("(define x 1) (set! x 10) x"), 10)

    def test_rest_parameters(self):
        self.assertEqual(self.ev("(define (f a &rest rest) (list a rest)) (f 1 2 3)"),
                         [1, [2, 3]])
        self.assertEqual(self.ev("(define (f . args) args) (f 1 2)"), [1, 2])
        self.assertEqual(self.ev("(define f (lambda args args)) (f 1 2)"), [1, 2])

    def test_arity_errors(self):
        self.assertError("((lambda (x) x))", "expected 1 arguments")
        self.assertError("((lambda (x) x) 1 2)", "expected 1 arguments")

    def test_closures_capture_environment(self):
        self.assertEqual(
            self.ev("""
                (define (make-adder k) (lambda (x) (+ x k)))
                (define add7 (make-adder 7))
                (add7 35)
            """),
            42,
        )

    def test_closure_state_survives(self):
        self.assertEqual(
            self.ev("""
                (define (counter)
                  (let ((n 0))
                    (lambda () (set! n (+ n 1)) n)))
                (define c (counter))
                (c) (c) (c)
            """),
            3,
        )

    def test_if_variants(self):
        self.assertEqual(self.ev("(if #t 1 2)"), 1)
        self.assertEqual(self.ev("(if #f 1 2)"), 2)
        self.assertEqual(self.ev("(if #f 1)"), lisp.VOID)
        self.assertEqual(self.ev("(if '() 1 2)"), 2)
        self.assertEqual(self.ev("(if 0 1 2)"), 1)

    def test_let_family(self):
        self.assertEqual(self.ev("(let ((x 2) (y 3)) (+ x y))"), 5)
        self.assertEqual(self.ev("(let* ((x 2) (y (* x 3))) y)"), 6)
        self.assertEqual(
            self.ev("(letrec ((f (lambda (n) (if (= n 0) 1 (* n (f (- n 1))))))) (f 5))"),
            120,
        )
        self.assertEqual(self.ev("(let loop ((i 0)) (if (< i 3) (loop (+ i 1)) i))"), 3)

    def test_internal_defines(self):
        self.assertEqual(
            self.ev("""
                (define (f x)
                  (define y 2)
                  (define (g z) (* z y))
                  (g x))
                (f 21)
            """),
            42,
        )

    def test_cond_and_case(self):
        self.assertEqual(self.ev("(cond (#f 1) (#t 2) (else 3))"), 2)
        self.assertEqual(self.ev("(cond (#f 1) (else 3))"), 3)
        self.assertEqual(self.ev("(cond ((+ 1 2)))"), 3)
        self.assertEqual(self.ev("(cond ((assv 2 '((1 a) (2 b))) => cadr) (else 'no))"), lisp.sym("b"))
        self.assertEqual(self.ev("(case 3 ((1 2) 'a) ((3 4) 'b) (else 'c))"), lisp.sym("b"))
        self.assertEqual(self.ev("(case 9 ((1 2) 'a) (else 'c))"), lisp.sym("c"))

    def test_boolean_forms(self):
        self.assertEqual(self.ev("(and 1 2 3)"), 3)
        self.assertEqual(self.ev("(and 1 #f 3)"), False)
        self.assertEqual(self.ev("(and)"), True)
        self.assertEqual(self.ev("(or #f 2 3)"), 2)
        self.assertEqual(self.ev("(or #f #f)"), False)
        self.assertEqual(self.ev("(or)"), False)
        self.assertEqual(self.ev("(when #t 1 2)"), 2)
        self.assertEqual(self.ev("(when #f 1)"), lisp.VOID)
        self.assertEqual(self.ev("(unless #f 7)"), 7)
        self.assertEqual(self.ev("(unless #t 7)"), lisp.VOID)

    def test_quasiquote(self):
        self.assertEqual(self.ev_str("`(a ,(+ 1 2) ,@(list 4 5))"), "(a 3 4 5)")
        self.assertEqual(self.ev_str("`(a `(b ,(+ 1 2)))"), "(a (quasiquote (b (unquote (+ 1 2)))))")
        self.assertEqual(self.ev_str("(let ((x 1)) `,x)"), "1")

    def test_begin_and_void(self):
        self.assertEqual(self.ev("(begin 1 2 3)"), 3)
        self.assertEqual(self.ev("(begin)"), lisp.VOID)

    def test_unbound_variable(self):
        self.assertError("nope", "unbound variable: nope")
        self.assertError("(set! nope 1)", "unbound variable: nope")

    def test_tail_calls_run_in_constant_stack(self):
        self.assertEqual(
            self.ev("""
                (define (loop n acc)
                  (if (= n 0) acc (loop (- n 1) (+ acc 1))))
                (loop 100000 0)
            """),
            100000,
        )

    def test_tail_call_through_and_or_begin(self):
        self.assertEqual(self.ev("(define (f n) (or (= n 0) (f (- n 1)))) (f 20000)"), True)
        self.assertEqual(self.ev("(define (f n) (and #t (if (= n 0) 'ok (f (- n 1))))) (f 20000)"), lisp.sym("ok"))
        self.assertEqual(self.ev("(define (f n) (if (= n 0) 'ok (begin (f (- n 1))))) (f 20000)"), lisp.sym("ok"))


class TestMacros(Base):
    def test_twice(self):
        self.assertEqual(
            self.ev("""
                (define-macro (twice &rest body) `(begin ,@body ,@body))
                (define n 0)
                (twice (set! n (+ n 1)))
                n
            """),
            2,
        )

    def test_swap_is_safe_with_gensym(self):
        self.assertEqual(
            self.ev("""
                (define tmp 1)
                (define other 2)
                (swap! tmp other)
                (list tmp other)
            """),
            [2, 1],
        )

    def test_while_and_dotimes(self):
        self.assertEqual(self.ev("(define i 0) (while (< i 4) (set! i (+ i 1))) i"), 4)
        self.assertEqual(self.ev("(define total 0) (dotimes (k 5) (set! total (+ total k))) total"), 10)

    def test_macro_arguments_are_unevaluated(self):
        self.assertEqual(
            self.ev("""
                (define-macro (quoted x) `(quote ,x))
                (quoted (+ 1 2))
            """),
            [lisp.sym("+"), 1, 2],
        )

    def test_assert_failure_carries_the_form(self):
        self.assertError("(assert (= 1 2))", "assertion failed")


class TestBuiltins(Base):
    def test_list_surgery(self):
        self.assertEqual(self.ev("(cons 1 '(2 3))"), [1, 2, 3])
        self.assertEqual(self.ev("(car '(1 2))"), 1)
        self.assertEqual(self.ev("(cdr '(1 2 3))"), [2, 3])
        self.assertEqual(self.ev("(cadr '(1 2 3))"), 2)
        self.assertEqual(self.ev("(caddr '(1 2 3))"), 3)
        self.assertEqual(self.ev("(cadddr '(1 2 3 4))"), 4)
        self.assertEqual(self.ev("(length '(a b c))"), 3)
        self.assertEqual(self.ev("(append '(1) '(2) '())"), [1, 2])
        self.assertEqual(self.ev("(reverse '(1 2 3))"), [3, 2, 1])
        self.assertEqual(self.ev("(list-ref '(a b c) 1)"), lisp.sym("b"))
        self.assertEqual(self.ev("(list-tail '(a b c) 1)"), [lisp.sym("b"), lisp.sym("c")])
        self.assertEqual(self.ev("(last '(1 2 3))"), 3)
        self.assertEqual(self.ev("(take '(1 2 3 4) 2)"), [1, 2])
        self.assertEqual(self.ev("(drop '(1 2 3 4) 2)"), [3, 4])

    def test_cons_rejects_improper_lists(self):
        self.assertError("(cons 1 2)", "no dotted pairs")

    def test_search(self):
        self.assertEqual(self.ev("(memv 2 '(1 2 3))"), [2, 3])
        self.assertEqual(self.ev("(member '(2) '((1) (2) (3)))"), [[2], [3]])
        self.assertEqual(self.ev("(memq 'c '(a b c))"), [lisp.sym("c")])
        self.assertEqual(self.ev("(memq 'z '(a b c))"), False)
        self.assertEqual(self.ev("(assoc \"b\" '((\"a\" 1) (\"b\" 2)))"), ["b", 2])
        self.assertEqual(self.ev("(assv 3 '((1 a) (3 b)))"), [3, lisp.sym("b")])
        self.assertEqual(self.ev("(assq 'x '((x 1)))"), [lisp.sym("x"), 1])

    def test_higher_order(self):
        self.assertEqual(self.ev("(map (lambda (x) (* 2 x)) '(1 2 3))"), [2, 4, 6])
        self.assertEqual(self.ev("(map + '(1 2) '(10 20))"), [11, 22])
        self.assertEqual(self.ev("(filter odd? '(1 2 3 4 5))"), [1, 3, 5])
        # foldl is (elem, acc) -> acc; ((0 - 1) - 2) - 3 would be -6, this order gives 2.
        self.assertEqual(self.ev("(foldl - 0 '(1 2 3))"), 2)
        self.assertEqual(self.ev("(foldr - 0 '(1 2 3))"), 2)
        self.assertEqual(self.ev("(apply + 1 2 '(3 4))"), 10)
        self.assertEqual(self.ev("(sort '(3 1 2) <)"), [1, 2, 3])
        self.assertEqual(
            self.ev("(sort '((b 2) (a 1) (c 3)) (lambda (p q) (string<? (symbol->string (car p)) (symbol->string (car q)))))"),
            [[lisp.sym("a"), 1], [lisp.sym("b"), 2], [lisp.sym("c"), 3]],
        )

    def test_iota_and_range(self):
        self.assertEqual(self.ev("(iota 4)"), [0, 1, 2, 3])
        self.assertEqual(self.ev("(iota 3 10)"), [10, 11, 12])
        self.assertEqual(self.ev("(range 3)"), [0, 1, 2])
        self.assertEqual(self.ev("(range 2 5)"), [2, 3, 4])

    def test_strings(self):
        self.assertEqual(self.ev('(string-append "a" "b" "c")'), "abc")
        self.assertEqual(self.ev('(string-length "hello")'), 5)
        self.assertEqual(self.ev('(substring "hello" 1 3)'), "el")
        self.assertEqual(self.ev('(string->list "abc")'), ["a", "b", "c"])
        self.assertEqual(self.ev('(list->string (list "a" "b"))'), "ab")
        self.assertEqual(self.ev('(string->symbol "foo")'), lisp.sym("foo"))
        self.assertEqual(self.ev('(symbol->string \'foo)'), "foo")
        self.assertEqual(self.ev('(string->number "42")'), 42)
        self.assertEqual(self.ev('(string->number "x")'), False)
        self.assertEqual(self.ev('(number->string 42)'), "42")
        self.assertEqual(self.ev('(string-upcase "abc")'), "ABC")
        self.assertEqual(self.ev('(string-split "a,b" ",")'), ["a", "b"])
        self.assertEqual(self.ev('(string-join (list "a" "b") "-")'), "a-b")
        self.assertEqual(self.ev('(string=? "a" "a")'), True)
        self.assertEqual(self.ev('(char->integer "A")'), 65)
        self.assertEqual(self.ev('(integer->char 65)'), "A")

    def test_predicates(self):
        self.assertEqual(self.ev("(number? 1)"), True)
        self.assertEqual(self.ev("(number? #t)"), False)
        self.assertEqual(self.ev("(integer? 1.0)"), False)
        self.assertEqual(self.ev('(string? "s")'), True)
        self.assertEqual(self.ev("(symbol? 's)"), True)
        self.assertEqual(self.ev("(null? '())"), True)
        self.assertEqual(self.ev("(pair? '())"), False)
        self.assertEqual(self.ev("(procedure? car)"), True)
        self.assertEqual(self.ev("(procedure? 'car)"), False)
        self.assertEqual(self.ev("(boolean? #f)"), True)
        self.assertEqual(self.ev("(zero? 0)"), True)
        self.assertEqual(self.ev("(even? 4)"), True)
        self.assertEqual(self.ev("(odd? 3)"), True)

    def test_equality(self):
        self.assertEqual(self.ev("(eq? 'a 'a)"), True)
        self.assertEqual(self.ev("(eqv? 1 1.0)"), True)
        self.assertEqual(self.ev("(equal? '(1 (2)) '(1 (2)))"), True)
        self.assertEqual(self.ev("(equal? '(1 2) '(2 1))"), False)
        self.assertEqual(self.ev("(equal? #t 1)"), False)
        self.assertEqual(self.ev("(= 1 1.0)"), True)

    def test_control(self):
        self.assertEqual(self.ev("(call/cc (lambda (k) (+ 1 (k 42))))"), 42)
        self.assertEqual(
            self.ev("(catch (lambda () (raise \"boom\")) (lambda (m) m))"), "boom"
        )
        self.assertEqual(self.ev('(eval (read "(+ 20 22)"))'), 42)
        self.assertEqual(self.ev("(void)"), lisp.VOID)

    def test_output(self):
        self.ev('(display "a") (write "a") (newline)')
        self.assertEqual(self.out.getvalue(), 'a"a"\n')

    def test_gensym_is_unique(self):
        a = self.ev("(gensym)")
        b = self.ev("(gensym)")
        self.assertNotEqual(lisp.write_str(a), lisp.write_str(b))

    def test_help_and_exit(self):
        self.ev('(help "string-append")')
        self.assertIn("string-append", self.out.getvalue())
        with self.assertRaises(SystemExit):
            self.ev("(exit 3)")


class TestPrelude(Base):
    def test_quicksort_and_insertion_sort(self):
        self.assertEqual(self.ev("(quicksort '(5 3 8 1 2 9 0) <)"), [0, 1, 2, 3, 5, 8, 9])
        self.assertEqual(self.ev("(insertion-sort '(5 3 8 1) <)"), [1, 3, 5, 8])
        self.assertEqual(self.ev("(quicksort '() <)"), [])

    def test_list_helpers(self):
        self.assertEqual(self.ev("(flatten '(1 (2 (3 4)) 5))"), [1, 2, 3, 4, 5])
        self.assertEqual(self.ev("(sum '(1 2 3 4))"), 10)
        self.assertEqual(self.ev("(average '(1 2 3 4))"), 2.5)
        self.assertEqual(self.ev("(zip '(a b) '(1 2))"),
                         [[lisp.sym("a"), 1], [lisp.sym("b"), 2]])
        self.assertEqual(self.ev("(take-while odd? '(1 3 4 5))"), [1, 3])
        self.assertEqual(self.ev("(drop-while odd? '(1 3 4 5))"), [4, 5])
        self.assertEqual(self.ev("(count-if even? '(1 2 4 5 6))"), 3)
        self.assertEqual(self.ev("(any? even? '(1 3 4))"), True)
        self.assertEqual(self.ev("(all? even? '(2 4 6))"), True)
        self.assertEqual(self.ev("(nth 2 '(a b c))"), lisp.sym("c"))

    def test_compose(self):
        self.assertEqual(self.ev("((compose 1+ (lambda (x) (* x 2))) 10)"), 21)
        self.assertEqual(self.ev("((compose) 5)"), 5)

    def test_range_sum(self):
        self.assertEqual(self.ev("(range-sum 1 100)"), 5050)

    def test_string_helpers(self):
        self.assertEqual(self.ev('(string-repeat "ab" 3)'), "ababab")
        self.assertEqual(self.ev('(string-pad-left "7" 3 "0")'), "007")


class TestMetaEvaluator(unittest.TestCase):
    """Integration: a Lisp inside the Lisp."""

    @classmethod
    def setUpClass(cls):
        cls.out = io.StringIO()
        cls.interp = lisp.Interp(out=cls.out.write)
        cls.interp.load(os.path.join(HERE, "meta.lisp"))

    def ev(self, source):
        return lisp.write_str(self.interp.run(source))

    def test_arithmetic(self):
        self.assertEqual(self.ev("(meval '(+ (* 6 7) 15) '())"), "57")

    def test_closure(self):
        self.assertEqual(self.ev("(meval '((lambda (x) (* x x)) 12) '())"), "144")

    def test_environment(self):
        self.assertEqual(self.ev("(meval '(* a b) '((a 6) (b 7)))"), "42")

    def test_nested_lambda(self):
        self.assertEqual(
            self.ev("(meval '(((lambda (x) (lambda (y) (+ x y))) 40) 2) '())"), "42"
        )


class TestQueens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.interp = lisp.Interp(out=lambda _s: None)
        cls.interp.load(os.path.join(HERE, "prelude.lisp"))
        cls.interp.load(os.path.join(HERE, "queens.lisp"))

    def test_counts(self):
        expected = {1: 1, 2: 0, 3: 0, 4: 2, 5: 10, 6: 4, 7: 40, 8: 92}
        for n, count in expected.items():
            self.assertEqual(self.interp.run(f"(count-queens {n})"), count, n)

    def test_first_solution(self):
        self.assertEqual(
            lisp.write_str(self.interp.run("(car (queens 6))")), "(4 2 0 5 3 1)"
        )


class TestDemo(unittest.TestCase):
    def test_demo_runs_end_to_end(self):
        out = io.StringIO()
        interp = lisp.Interp(out=out.write)
        interp.load(os.path.join(HERE, "prelude.lisp"))
        interp.load(os.path.join(HERE, "demo.lisp"))
        text = out.getvalue()
        for expected in [
            "10!: 3628800",
            "counted: 200000",
            "fib 60: 1548008755920",
            "first even: 8",
            "meval of a nested lambda: 42",
        ]:
            self.assertIn(expected, text)
        self.assertNotIn("Traceback", text)


class TestLoadResolution(unittest.TestCase):
    def test_relative_load_resolves_against_loading_file(self):
        out = io.StringIO()
        interp = lisp.Interp(out=out.write)
        interp.load(os.path.join(HERE, "prelude.lisp"))
        # demo.lisp says (load "meta.lisp"); it must work even from another cwd.
        cwd = os.getcwd()
        try:
            os.chdir("/")
            interp.load(os.path.join(HERE, "demo.lisp"))
        finally:
            os.chdir(cwd)
        self.assertIn("meval: 57", out.getvalue())


if __name__ == "__main__":
    unittest.main()
