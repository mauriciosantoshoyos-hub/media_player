;;; Get the newest Media Player, build it, and start it.
;;;
;;;   guix repl -- start.scm [FILE or FOLDER ...]
;;;
;;; Works from inside the repo, or as a single file on its own.

(define repo-url "https://github.com/mauriciosantoshoyos-hub/media_player")

(define cache
  (string-append (or (getenv "XDG_CACHE_HOME")
                     (string-append (getenv "HOME") "/.cache"))
                 "/media-player"))

(define here (dirname (canonicalize-path (car (command-line)))))

(define (run . command)
  "Run COMMAND and return whether it succeeded."
  (zero? (status:exit-val (apply system* command))))

(define (stop message)
  (format (current-error-port) "~a~%" message)
  (exit 1))

(define (repo?  directory)
  (and (file-exists? (string-append directory "/.git"))
       (file-exists? (string-append directory "/guix.scm"))))

(define (fetch-repo)
  "Return the directory of an up-to-date copy of the repo."
  (let ((directory (if (repo? here) here (string-append cache "/repo"))))
    (cond ((not (repo? directory))
           (unless (run "git" "clone" repo-url directory)
             (stop "Could not download the repo.")))
          ;; Being offline is no reason not to play a file.
          ((not (run "git" "-C" directory "pull" "--ff-only" "--quiet"))
           (format (current-error-port)
                   "Could not update; using the version already here.~%")))
    directory))

(define (build directory)
  "Build the package in DIRECTORY and return where Guix put it."
  (let ((link (string-append cache "/current")))
    (unless (run "mkdir" "-p" cache)
      (stop (string-append "Could not create " cache)))
    ;; The link keeps "guix gc" from deleting the app, but Guix won't replace it.
    (when (false-if-exception (lstat link))
      (delete-file link))
    (unless (run "guix" "build" "-f" (string-append directory "/guix.scm")
                 "--root" link)
      (stop "Could not build the package."))
    (readlink link)))

(let ((program (string-append (build (fetch-repo)) "/bin/media-player")))
  (apply execl program program (cdr (command-line))))
