#!/usr/bin/env python3
"""
amboot_catch.py  --  Catch the Ambarella 'amboot>' bootloader shell over UART.

The SimpliCam (Ambarella S2L) has no bootloader password. If you spam Enter on
the serial line while it powers on, amboot stops auto-boot and drops to an
'amboot>' prompt. This script automates that race so you (or an agent session)
land reliably at the prompt, then either hands you an interactive terminal or
runs commands and exits.

Serial defaults (from the session notes): COM3 @ 115200 8N1, no flow control.

------------------------------------------------------------------------------
USAGE
------------------------------------------------------------------------------
Power-cycle the camera right AFTER you start the script (it spams Enter and
waits for the prompt).

  # Catch the prompt, then drop into an interactive terminal (Ctrl-] to quit):
  python amboot_catch.py

  # Catch, then boot a one-time root shell (init=/bin/sh), then hand you the
  # live serial console so you can type at the root '/ #' shell:
  python amboot_catch.py --boot-root

  # Catch, run one or more amboot commands, print their output, and exit:
  python amboot_catch.py --cmd "show ptb" --cmd "help boot"

  # Just confirm you can catch it (prints the prompt and exits):
  python amboot_catch.py --catch-only

Common options:
  --port COM3        serial port (default COM3)
  --baud 115200      baud rate (default 115200)
  --timeout 120      seconds to keep spamming before giving up (default 120)
  --log FILE         tee everything read from the serial line into FILE

------------------------------------------------------------------------------
USE FROM ANOTHER SCRIPT / AGENT
------------------------------------------------------------------------------
  from amboot_catch import AmbootCatcher

  with AmbootCatcher(port="COM3") as a:
      a.catch()                       # blocks until 'amboot>' (raises on timeout)
      out = a.command("show ptb")     # run a command, return its output text
      print(out)
      a.boot_root_shell()             # kick off init=/bin/sh root boot
"""

import argparse
import sys
import threading
import time

try:
    import serial  # pyserial
except ImportError:
    sys.exit("pyserial is required:  pip install pyserial")


# The one-time root boot line from the session notes. Nothing is written to
# flash; a normal power-cycle returns the camera to stock.
ROOT_BOOT_CMD = (
    "boot console=ttyS0 ubi.mtd=lnx root=ubi0:rootfs ro "
    "rootfstype=ubifs init=/bin/sh"
)

PROMPT = b"amboot>"


class AmbootTimeout(Exception):
    """Raised when the amboot prompt was not seen within the timeout."""


class AmbootCatcher:
    """Open a UART, race amboot's auto-boot, and talk to the prompt."""

    def __init__(self, port="COM3", baud=115200, timeout=120, logfile=None,
                 interrupt=b"\r", interrupt_interval=0.02, echo=True):
        self.port = port
        self.baud = baud
        self.timeout = timeout
        self.logfile = logfile
        self.interrupt = interrupt          # byte(s) sent to break auto-boot
        self.interrupt_interval = interrupt_interval
        self.echo = echo                    # print serial output to stdout
        self.ser = None
        self._log_fh = None

    # -- context manager ---------------------------------------------------
    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()

    def open(self):
        self.ser = serial.Serial(
            self.port, self.baud,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.05,
            rtscts=False, dsrdtr=False, xonxoff=False,
        )
        if self.logfile:
            self._log_fh = open(self.logfile, "ab")
        return self.ser

    def close(self):
        if self.ser and self.ser.is_open:
            self.ser.close()
        if self._log_fh:
            self._log_fh.close()
            self._log_fh = None

    # -- low-level io ------------------------------------------------------
    def _emit(self, data: bytes):
        """Send bytes read from serial to stdout and/or the log file."""
        if self.echo:
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        if self._log_fh:
            self._log_fh.write(data)
            self._log_fh.flush()

    def _read_some(self) -> bytes:
        n = self.ser.in_waiting
        data = self.ser.read(n if n else 1)
        if data:
            self._emit(data)
        return data

    # -- the race ----------------------------------------------------------
    def catch(self) -> bool:
        """Spam the interrupt byte until the 'amboot>' prompt appears.

        Returns True on success; raises AmbootTimeout if the deadline passes.
        """
        self.ser.reset_input_buffer()
        deadline = time.time() + self.timeout
        tail = b""
        last_poke = 0.0
        sys.stderr.write(
            f"[amboot_catch] spamming Enter on {self.port} @ {self.baud} -- "
            f"POWER-CYCLE THE CAMERA NOW (waiting up to {self.timeout}s)\n")
        sys.stderr.flush()

        while time.time() < deadline:
            now = time.time()
            if now - last_poke >= self.interrupt_interval:
                self.ser.write(self.interrupt)
                last_poke = now
            data = self._read_some()
            if data:
                tail = (tail + data)[-256:]
                if PROMPT in tail:
                    # Drain the burst of repeated prompts, settle on a clean one.
                    time.sleep(0.3)
                    self._read_some()
                    sys.stderr.write("\n[amboot_catch] caught amboot> prompt\n")
                    sys.stderr.flush()
                    return True
        raise AmbootTimeout(
            f"amboot> not seen within {self.timeout}s on {self.port}")

    # -- command execution -------------------------------------------------
    def command(self, cmd: str, settle=0.6) -> str:
        """Send one amboot command and return everything read until it idles.

        Assumes you are already at the prompt (call catch() first).
        """
        self.ser.reset_input_buffer()
        self.ser.write(cmd.encode() + b"\r")
        buf = bytearray()
        quiet_since = time.time()
        # Collect until the line goes quiet for `settle` seconds.
        while time.time() - quiet_since < settle:
            data = self._read_some()
            if data:
                buf.extend(data)
                quiet_since = time.time()
        return buf.decode(errors="replace")

    def boot_root_shell(self):
        """Issue the one-time init=/bin/sh root boot. Does not return output;
        follow with interact() to use the resulting root shell."""
        sys.stderr.write("[amboot_catch] booting one-time root shell "
                         "(init=/bin/sh)\n")
        sys.stderr.flush()
        self.ser.write(ROOT_BOOT_CMD.encode() + b"\r")

    # -- interactive passthrough -------------------------------------------
    def interact(self, escape=b"\x1d"):
        """Bridge the terminal to the serial line until `escape` (Ctrl-]) is
        pressed. Works on Windows and POSIX."""
        sys.stderr.write("[amboot_catch] interactive -- press Ctrl-] to quit\n")
        sys.stderr.flush()
        stop = threading.Event()

        def reader():
            while not stop.is_set():
                try:
                    self._read_some()
                except (OSError, serial.SerialException):
                    break
                time.sleep(0.005)

        t = threading.Thread(target=reader, daemon=True)
        t.start()
        try:
            self._stdin_loop(escape, stop)
        finally:
            stop.set()
            t.join(timeout=1)

    def _stdin_loop(self, escape, stop):
        if sys.platform == "win32":
            import msvcrt
            while not stop.is_set():
                if msvcrt.kbhit():
                    ch = msvcrt.getch()
                    if ch == escape:
                        break
                    # Enter key -> CR, which amboot and the shell expect.
                    if ch in (b"\r", b"\n"):
                        ch = b"\r"
                    self.ser.write(ch)
                else:
                    time.sleep(0.01)
        else:
            import termios, tty
            fd = sys.stdin.fileno()
            old = termios.tcgetattr(fd)
            try:
                tty.setraw(fd)
                while not stop.is_set():
                    ch = sys.stdin.buffer.read(1)
                    if not ch or ch == escape:
                        break
                    if ch == b"\n":
                        ch = b"\r"
                    self.ser.write(ch)
            finally:
                termios.tcsetattr(fd, termios.TCSADRAIN, old)


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Catch the Ambarella amboot> bootloader shell over UART.")
    p.add_argument("--port", default="COM3", help="serial port (default COM3)")
    p.add_argument("--baud", type=int, default=115200, help="baud (default 115200)")
    p.add_argument("--timeout", type=float, default=120,
                   help="seconds to spam before giving up (default 120)")
    p.add_argument("--log", help="tee serial output into this file")
    p.add_argument("--cmd", action="append", default=[],
                   help="run an amboot command then exit (repeatable)")
    p.add_argument("--boot-root", action="store_true",
                   help="after catching, boot a one-time root shell and "
                        "hand you the live console")
    p.add_argument("--catch-only", action="store_true",
                   help="catch the prompt and exit (no interaction)")
    p.add_argument("--interrupt", default="cr", choices=["cr", "lf", "crlf", "ctrlc"],
                   help="byte spammed to break auto-boot (default cr = Enter)")
    args = p.parse_args(argv)

    interrupt = {"cr": b"\r", "lf": b"\n", "crlf": b"\r\n",
                 "ctrlc": b"\x03"}[args.interrupt]

    a = AmbootCatcher(port=args.port, baud=args.baud, timeout=args.timeout,
                      logfile=args.log, interrupt=interrupt)
    try:
        a.open()
    except serial.SerialException as e:
        sys.exit(f"could not open {args.port}: {e}")

    try:
        try:
            a.catch()
        except AmbootTimeout as e:
            sys.exit(f"[amboot_catch] {e}")

        if args.catch_only:
            return

        if args.cmd:
            for c in args.cmd:
                sys.stderr.write(f"\n[amboot_catch] > {c}\n")
                a.command(c)        # output is echoed live via _emit
            return

        if args.boot_root:
            a.boot_root_shell()
            a.interact()
            return

        # default: interactive amboot shell
        a.interact()
    finally:
        a.close()


if __name__ == "__main__":
    main()
