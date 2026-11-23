#!/usr/bin/env python3
"""
camcmd.py -- run one shell command on the SimpliCam over its open telnet root shell.

The camera runs `telnetd -l /bin/sh` at boot (no login). Windows has no telnet
client, so this opens a raw socket, strips telnet IAC negotiation bytes, sends
the command followed by an echoed end-marker, and prints the output.

Usage:
  python camcmd.py "<command>" [timeout_seconds]
  python camcmd.py "/opt/simplisafe/camera/bin/shutter.sh open"

Camera IP defaults to 192.168.0.26; override with the CAM_IP environment variable.

Notes:
  * The telnet shell's PATH lacks /bin. Prefix commands with
    `export PATH=/bin:/sbin:/usr/bin:/usr/sbin:$PATH;` when using busybox tools.
  * From Git Bash, set MSYS_NO_PATHCONV=1 so arguments like /sbin/reboot are
    not rewritten into Windows paths.
  * Very long command lines (>~1 KB) get cut by the camera's terminal; send
    large payloads in chunks.
"""
import os, re, socket, sys, time

if len(sys.argv) < 2:
    sys.exit(__doc__)
cmd = sys.argv[1]
tmo = float(sys.argv[2]) if len(sys.argv) > 2 else 20
host = os.environ.get("CAM_IP", "192.168.0.26")
MARK = "__DONE%d__" % int(time.time())

s = socket.create_connection((host, 23), timeout=8)
s.settimeout(0.5)


def rd(t):
    b = b""
    end = time.time() + t
    while time.time() < end:
        try:
            d = s.recv(65536)
            if not d:
                break
            b += d
        except socket.timeout:
            pass
        if MARK.encode() in b:
            break
    return b


time.sleep(1.2)
s.sendall(b"/bin/stty -echo; PS1=''\n")  # stop the shell echoing our command back
time.sleep(0.4)
rd(0.6)  # swallow banner / prompt / stty echo
# Split the marker in the command so only the real output contains it intact.
s.sendall(("(" + cmd + ") 2>&1; echo " + MARK[:4] + "''" + MARK[4:] + "\n").encode())
b = rd(tmo)
t = re.sub(rb"\xff[\xfb-\xfe].", b"", b).decode("utf-8", "replace").replace("\r", "")
print(t.split(MARK)[0].strip("\n"))
s.sendall(b"exit\n")
s.close()
