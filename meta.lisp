;;; A miniature evaluator written in the host Lisp.
;;;
;;; It has its own closure representation -- (closure params body env) -- and
;;; its own environment model (association lists), so it exercises symbols,
;;; list surgery and higher-order functions from the host.  Host procedures
;;; stay ordinary values, which is what lets the mini evaluator borrow `apply`.

(define (m-lookup name env)
  (let ((entry (assoc name env)))
    (if entry
        (cadr entry)
        ;; Falling back to the host environment is what makes primitives and
        ;; host procedures visible to the mini evaluator.
        (eval name))))

(define (m-extend params args env)
  (if (null? params)
      env
      (cons (list (car params) (car args))
            (m-extend (cdr params) (cdr args) env))))

(define (meval expr env)
  (cond
    ((symbol? expr) (m-lookup expr env))
    ((not (pair? expr)) expr)
    ((eq? (car expr) 'quote) (cadr expr))
    ((eq? (car expr) 'if)
     (if (meval (cadr expr) env)
         (meval (caddr expr) env)
         (meval (cadddr expr) env)))
    ((eq? (car expr) 'lambda)
     (list 'closure (cadr expr) (cddr expr) env))
    (else
     (mapply (meval (car expr) env)
             (map (lambda (arg) (meval arg env)) (cdr expr))))))

(define (mapply proc args)
  (cond
    ((procedure? proc) (apply proc args))
    ((and (pair? proc) (eq? (car proc) 'closure))
     (let ((params (cadr proc))
           (body (caddr proc))
           (env (cadddr proc)))
       ;; Single-expression bodies only: that is all the demos need.
       (meval (car body) (m-extend params args env))))
    (else (error "mapply: not applicable:" proc))))
