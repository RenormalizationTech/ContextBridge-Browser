# Shared Finder entry point. Resolve all project paths relative to this script.
set -u
finish() {
  if [[ -t 0 ]]; then
    read -r '?Press Return to close. '
  fi
  exit "$1"
}

print 'ContextBridge Browser — macOS setup'
case "${1:-}" in
  --install-helper-copy) ;;
  --uninstall)
    print 'Remove the shared helper for Chrome and Edge, including installed helper copies?'
    read -r 'answer?Type yes to remove it: '
    if [[ "${answer:-}" != yes ]]; then
      print 'Cancelled. Nothing was removed.'
      finish 0
    fi ;;
  *) print -u2 'Use Install.command or Uninstall.command.'; finish 1 ;;
esac

# Skip the Apple developer-tools stub if no developer directory is selected.
for python in "${commands[python3]:-}" /opt/homebrew/bin/python3 /usr/local/bin/python3 \
              /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /usr/bin/python3; do
  [[ -x "$python" ]] || continue
  if [[ "${python:A}" == /usr/bin/python3 ]] && ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
    continue
  fi
  if "$python" -I -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    typeset -U path
    path+=("$HOME/.local/bin" /opt/homebrew/bin /usr/local/bin)
    "$python" -B "${0:A:h}/register.py" "$1"
    finish $?
  fi
done
print -u2 'Python 3.9 or newer is required. Install Python for macOS from https://www.python.org/downloads/macos/ and retry.'
finish 1
