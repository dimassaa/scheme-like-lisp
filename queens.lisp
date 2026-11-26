;;; N-queens: a real search problem solved with plain lists and closures.
;;;
;;; `queens` returns every solution as a list of columns, one per row.
;;; A column is safe if no earlier queen shares its file or either diagonal.

(define (safe? col board distance)
  (cond
    ((null? board) #t)
    ((= (car board) col) #f)
    ((= (abs (- (car board) col)) distance) #f)
    (else (safe? col (cdr board) (+ distance 1)))))

(define (queens n)
  (define (place rows-left board)
    (if (= rows-left 0)
        (list board)
        (apply append
               (map (lambda (col)
                      (if (safe? col board 1)
                          (place (- rows-left 1) (cons col board))
                          '()))
                    (iota n)))))
  (place n '()))

(define (count-queens n) (length (queens n)))
