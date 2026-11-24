"""Held leader for Claude; child stderr goes only to the native adapter pipe."""
import os
import signal
import subprocess
import sys


def main():
    fd=int(sys.argv[1])
    if fd!=3:os.dup2(fd,3);os.close(fd)
    try:
        child=subprocess.Popen(sys.argv[2:],stdin=None,stdout=None,stderr=None,pass_fds=(3,))
        os.close(3);child.wait()
    except OSError:
        pass
    for fd in (0,1,2,3):
        try:os.close(fd)
        except OSError:pass
    while True:signal.pause()


if __name__=='__main__':main()
