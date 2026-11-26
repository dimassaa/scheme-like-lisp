;;; Standard library.  Everything here is written in the Lisp itself.

(define (identity x) x)

(define (const x) (lambda (ignored) x))

(define (compose &rest fns)
  (if (null? fns)
      identity
      (lambda (x)
        (foldl (lambda (f acc) (f acc)) x (reverse fns)))))

(define (1+ x) (+ x 1))
(define (1- x) (- x 1))

(define (sum lst) (foldl + 0 lst))

(define (average lst) (/ (sum lst) (length lst)))

(define (nth n lst) (list-ref lst n))

(define (zip a b)
  (if (or (null? a) (null? b))
      '()
      (cons (list (car a) (car b)) (zip (cdr a) (cdr b)))))

(define (enumerate lst)
  (let loop ((rest lst) (i 0) (acc '()))
    (if (null? rest)
        (reverse acc)
        (loop (cdr rest) (+ i 1) (cons (list i (car rest)) acc)))))

(define (flatten tree)
  (cond ((null? tree) '())
        ((list? tree) (apply append (map flatten tree)))
        (else (list tree))))

(define (any? pred lst)
  (cond ((null? lst) #f)
        ((pred (car lst)) #t)
        (else (any? pred (cdr lst)))))

(define (all? pred lst)
  (cond ((null? lst) #t)
        ((pred (car lst)) (all? pred (cdr lst)))
        (else #f)))

(define (count-if pred lst)
  (foldl (lambda (x acc) (if (pred x) (+ acc 1) acc)) 0 lst))

(define (take-while pred lst)
  (if (and (not (null? lst)) (pred (car lst)))
      (cons (car lst) (take-while pred (cdr lst)))
      '()))

(define (drop-while pred lst)
  (if (and (not (null? lst)) (pred (car lst)))
      (drop-while pred (cdr lst))
      lst))

(define (insert x lst less?)
  (cond ((null? lst) (list x))
        ((less? x (car lst)) (cons x lst))
        (else (cons (car lst) (insert x (cdr lst) less?)))))

(define (insertion-sort lst less?)
  (foldl (lambda (x acc) (insert x acc less?)) '() lst))

(define (quicksort lst less?)
  (if (null? lst)
      '()
      (let ((pivot (car lst)) (rest (cdr lst)))
        (append
          (quicksort (filter (lambda (x) (less? x pivot)) rest) less?)
          (list pivot)
          (quicksort (filter (lambda (x) (not (less? x pivot))) rest) less?)))))

(define (string-repeat s n)
  (apply string-append (map (lambda (_) s) (iota n))))

(define (string-pad-left s width pad)
  (string-append (string-repeat pad (max 0 (- width (string-length s)))) s))

(define (range-sum lo hi)
  (let loop ((i lo) (acc 0))
    (if (> i hi) acc (loop (+ i 1) (+ acc i)))))

;;; Macros.  Non-hygienic on purpose: simple and predictable.

(define-macro (while test &rest body)
  `(let loop ()
     (when ,test
       ,@body
       (loop))))

(define-macro (dotimes (i n) &rest body)
  `(let loop ((,i 0))
     (when (< ,i ,n)
       ,@body
       (loop (+ ,i 1)))))

(define-macro (swap! a b)
  (let ((tmp (gensym 'tmp)))
    `(let ((,tmp ,a))
       (set! ,a ,b)
       (set! ,b ,tmp)
       #t)))

(define-macro (assert expr)
  `(unless ,expr
     (error "assertion failed:" ',expr)))

;;; Small conveniences used by the demos.

(define (println . args)
  (for-each display args)
  (newline))

(define (show label value)
  (display label)
  (display ": ")
  (write value)
  (newline))
