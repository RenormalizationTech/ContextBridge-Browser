"""Private group leader for the experimental SDK supervisor.

Stays alive after the bridge exits so the supervisor can signal the owned group
before reaping its leader. Only a one-byte exit status is written to stderr.
"""
import os
import signal
import subprocess
import sys


def move_to_fd3(fd):
    if fd != 3:
        os.dup2(fd, 3)
        os.close(fd)


def main():
    status = b'1'
    try:
        move_to_fd3(int(sys.argv[1]))
        child = subprocess.Popen(sys.argv[2:], stdin=None, stdout=None,
                                 stderr=subprocess.DEVNULL, pass_fds=(3,))
        os.close(3)
        status = b'0' if child.wait() == 0 else b'1'
    except (OSError, ValueError):
        pass
    try:
        os.write(2, status)
    except OSError:
        pass
    for fd in (0, 1, 2, 3):
        try:
            os.close(fd)
        except OSError:
            pass
    while True:
        signal.pause()


if __name__ == '__main__':
    main()
