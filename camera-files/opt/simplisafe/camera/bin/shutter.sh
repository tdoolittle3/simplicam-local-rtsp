#!/bin/sh
export PATH=/bin:/sbin:/usr/bin:/usr/sbin:$PATH
# Privacy shutter control for SimpliCam. Motor driver: GPIO105 = open, GPIO104 = close (pulse ~0.5s).
# No position sensor; last commanded state is kept in /tmp/shutter_state.
G=/sys/class/gpio
for p in 104 105; do
  [ -e $G/gpio$p/value ] || echo $p > $G/export
  [ "$(cat $G/gpio$p/direction)" = out ] || echo out > $G/gpio$p/direction
done
pulse() { echo 0 > $G/gpio$2/value; echo 1 > $G/gpio$1/value; /bin/usleep 500000; echo 0 > $G/gpio$1/value; }
case "$1" in
  open)  pulse 105 104; echo open  > /tmp/shutter_state; echo open ;;
  close) pulse 104 105; echo closed > /tmp/shutter_state; echo closed ;;
  status) cat /tmp/shutter_state 2>/dev/null || echo unknown ;;
  *) echo "usage: $0 open|close|status"; exit 1 ;;
esac
