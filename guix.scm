;;; Guix package for Media Player.
;;; Install:  guix package -f guix.scm
;;; Develop:  guix shell -D -f guix.scm

(use-modules (guix packages)
             (guix gexp)
             (guix git-download)
             (guix utils)
             (guix build-system copy)
             ((guix licenses) #:prefix license:)
             (gnu packages bash)
             (gnu packages python)
             (gnu packages python-xyz)
             (gnu packages qt)
             (gnu packages video)
             (gnu packages xorg))

(package
  (name "media-player")
  (version "1.0.0")
  (source
   (local-file "." "media-player-checkout"
               #:recursive? #t
               #:select? (or (git-predicate (current-source-directory))
                             (const #t))))
  (build-system copy-build-system)
  (arguments
   (list
    #:install-plan
    #~'(("media_player" "share/media-player/media_player")
        ("data/media-player.desktop" "share/applications/")
        ("data/media-player.svg" "share/icons/hicolor/scalable/apps/")
        ("data/media-player.png" "share/icons/hicolor/256x256/apps/"))
    #:phases
    #~(modify-phases %standard-phases
        (add-before 'install 'check
          (lambda _
            (setenv "PYTHONDONTWRITEBYTECODE" "1")
            (invoke "python3" "-m" "unittest")))
        (add-after 'install 'create-launcher
          (lambda* (#:key inputs outputs #:allow-other-keys)
            (let* ((code (string-append #$output "/share/media-player"))
                   (bin (string-append #$output "/bin"))
                   (launcher (string-append bin "/media-player")))
              ;; The store is read-only, so Python cannot cache this at run time.
              (invoke "python3" "-m" "compileall" "-q"
                      "--invalidation-mode" "unchecked-hash" code)
              (mkdir-p bin)
              (call-with-output-file launcher
                (lambda (port)
                  (format port "#!~a
import sys
sys.path.insert(0, \"~a\")
from media_player.__main__ import main
sys.exit(main(sys.argv[1:]))
"
                          (search-input-file inputs "/bin/python3") code)))
              (chmod launcher #o555)
              (wrap-program launcher
                `("GUIX_PYTHONPATH" ":" prefix
                  (,(getenv "GUIX_PYTHONPATH")))
                `("QT_PLUGIN_PATH" ":" =
                  (,(search-input-directory inputs "/lib/qt6/plugins")))
                `("XDG_DATA_DIRS" ":" suffix
                  (,(string-append #$output "/share")))
                `("PATH" ":" prefix
                  ,(map (lambda (program)
                          (dirname (search-input-file inputs program)))
                        '("/bin/ffmpeg" "/bin/xset"))))))))))
  (inputs
   (list bash-minimal ffmpeg python python-mpv python-pyside-6 qtbase xset))
  (home-page "https://github.com/mauriciosantoshoyos-hub/media_player")
  (synopsis "Simple, visual player for any sound or video file")
  (description
   "Media Player opens any sound or video file.  A song becomes a ring drawn
from its own sound, which is also the control for moving through it; a video
fills the window.  Controls appear only when the mouse moves.")
  (license license:gpl3))
