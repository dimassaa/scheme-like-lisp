;;; Demo of the whole language.  Run: python3 lisp.py demo.lisp

(define (header title)
  (newline)
  (display "== ")
  (display title)
  (newline))

;;; ------------------------------------------------------------------ basics

(header "arithmetic and lists")
(show "exact division" (/ 12 4))
(show "inexact division" (/ 12 5))
(show "nested list" '(1 (2 3) "four" #t))
(show "append/reverse" (append '(1 2) '(3 4)))
(show "string ops" (string-append "lis" "p"))

(header "closures")
(define (make-counter)
  (let ((n 0))
    (lambda ()
      (set! n (+ n 1))
      n)))

(define counter (make-counter))
(counter)
(counter)
(show "third call" (counter))

(define (make-adder k) (lambda (x) (+ x k)))
(show "add5 of 37" ((make-adder 5) 37))

(header "let loop: factorial in constant stack")
(show "10!" (let loop ((i 1) (acc 1))
              (if (> i 10) acc (loop (+ i 1) (* acc i)))))

;;; --------------------------------------------------------- higher order

(header "higher-order functions")
(define xs '(5 2 9 1 5 6))
(show "filter odd" (filter odd? xs))
(show "map square" (map (lambda (x) (* x x)) xs))
(show "foldl +" (foldl + 0 xs))
(show "quicksort" (quicksort xs <))
(show "compose" ((compose (lambda (x) (* x 2)) 1+) 10))
(show "zip" (zip '(a b c) '(1 2 3)))
(show "any even" (any? even? xs))
(show "count > 4" (count-if (lambda (x) (> x 4)) xs))

;;; --------------------------------------------------------------- tail calls

(header "tail calls (200000 iterations)")
(define (count-up n)
  (let loop ((i 0) (acc 0))
    (if (= i n) acc (loop (+ i 1) (+ acc 1)))))
(show "counted" (count-up 200000))

;;; ------------------------------------------------------------------ macros

(header "macros")
(define-macro (unless* test &rest body)
  `(if ,test #f (begin ,@body)))

(define i 0)
(while (< i 5)
  (set! i (+ i 1)))
(show "while result" i)

(define a 1)
(define b 2)
(swap! a b)
(show "swapped" (list a b))

(unless* #f (display "unless* expanded correctly") (newline))

;;; ------------------------------------------------------------ continuations

(header "escape continuations")
(define (first-even lst)
  (call/cc
    (lambda (return)
      (for-each (lambda (x) (when (even? x) (return x))) lst)
      'none)))

(show "first even" (first-even '(3 7 8 9)))
(show "no even" (first-even '(3 7 9)))

;;; ------------------------------------------------------------- error handling

(header "errors")
(show "caught"
      (catch (lambda () (car '()))
             (lambda (message) (string-append "caught: " message))))
(show "still alive" (+ 1 2))

;;; --------------------------------------------------------- symbolic algebra

(header "symbolic differentiation")
(define (deriv expr var)
  (cond
    ((number? expr) 0)
    ((symbol? expr) (if (eq? expr var) 1 0))
    ((eq? (car expr) '+)
     (list '+ (deriv (cadr expr) var) (deriv (caddr expr) var)))
    ((eq? (car expr) '*)
     (list '+ (list '* (cadr expr) (deriv (caddr expr) var))
                (list '* (deriv (cadr expr) var) (caddr expr))))
    (else (error "deriv: unknown operator" (car expr)))))

(define (simplify expr)
  (if (not (pair? expr))
      expr
      (let ((op (car expr))
            (left (simplify (cadr expr)))
            (right (simplify (caddr expr))))
        (cond
          ((and (eq? op '+) (equal? left 0)) right)
          ((and (eq? op '+) (equal? right 0)) left)
          ((and (eq? op '*) (or (equal? left 0) (equal? right 0))) 0)
          ((and (eq? op '*) (equal? left 1)) right)
          ((and (eq? op '*) (equal? right 1)) left)
          (else (list op left right))))))

(show "d/dx (x * x)" (simplify (deriv '(* x x) 'x)))
(show "d/dx (x * (x + 3))" (simplify (deriv '(* x (+ x 3)) 'x)))

;;; ------------------------------------------------------- memoization (set!)

(header "memoized fibonacci")
(define fib
  (let ((cache '()))
    (lambda (n)
      (let ((hit (assv n cache)))
        (if hit
            (cadr hit)
            (let ((value (if (< n 2) n (+ (fib (- n 1)) (fib (- n 2))))))
              (set! cache (cons (list n value) cache))
              value))))))

(show "fib 60" (fib 60))

;;; ---------------------------------------------------------------- n-queens

(header "n-queens")
(load "queens.lisp")
(show "solutions for 6x6" (count-queens 6))
(show "solutions for 8x8" (count-queens 8))
(show "one 6x6 board" (car (queens 6)))

;;; -------------------------------------------------- the evaluator, evaluated

(header "a miniature evaluator running inside this one")
(load "meta.lisp")

(show "meval" (meval '(+ (* 6 7) 15) '()))
(show "meval with host procedure"
      (meval '((lambda (x) (* x x)) 12) '()))
(show "meval with an environment"
      (meval '(* a b) '((a 6) (b 7))))
(show "meval of a nested lambda"
      (meval '(((lambda (x) (lambda (y) (+ x y))) 40) 2) '()))

(header "done")
