# SimpliCam local RTSP

Rooting a SimpliSafe **SimpliCam** (Ambarella S2L, OV2732 1080p, BCM43362 Wi-Fi) to get a local RTSP video stream, independent of SimpliSafe's cloud.

**Status (2026-11-22):** working. VLC and FFmpeg on the LAN play the stream at

```
rtsp://192.168.0.26/video=video0
```

H.264 Main, 1920x1080, 20 fps, ~1.5 Mbps, no auth. The stream starts automatically at boot. Use RTSP-over-TCP on this congested Wi-Fi.

Audio is available with the explicit URL form: `rtsp://192.168.0.26/video=video0,audio=aac` (AAC 16 kHz mono) or `...,audio=opus` (Opus 48 kHz stereo). Plain `video=video0` stays video-only.

The full investigation history is in [SESSION_SUMMARY.md](SESSION_SUMMARY.md).

---

## Everything we had to do (in order)

1. **Serial access.** Soldered GND/RX/TX on the camera's UART pads to an FTDI FT232R (3.3 V, VCC not connected). Installed the FTDI VCP driver → COM3, 115200 8N1.
2. **Root shell.** Interrupted the amboot bootloader (no password) by spamming Enter at power-on, then booted with `init=/bin/sh` (see `tools/amboot_catch.py --boot-root`). Mounted the writable data volume with `mount -t ubifs ubi0:data /mnt`. The rootfs is read-only; all real config lives on the data volume that mounts over `/opt`.
3. **Persistent telnet root shell.** Added `telnetd -l /bin/sh &` to `applicationServices.sh` so later work could be done over Wi-Fi instead of serial (patch 03).
4. **Fixed Wi-Fi (hardware).** The camera kept failing the WPA2 handshake (`reason=15`). It was not a password or security problem. The **antenna lead on the AP6181 Wi-Fi module had come loose** when the case was opened for soldering. Reconnecting it took the signal from -85..-88 dBm at 1 Mbps to **-49 dBm at 65 Mbps**.
5. **Turned off Wi-Fi power-save.** The driver sat in `wl PM 2`, giving about 220 ms pings. NetworkManager's `powersave=2` did not help, so a loop in `applicationServices.sh` runs `wl PM 0` every 30 s (patch 03).
6. **Enabled the RTSP service.** SimpliSafe had set `enable = false` for `rtsp_svc` in `apps_launcher.acs` (patch 01).
7. **Enabled the RTP muxer (the real RTSP blocker).** RTSP accepted connections but never answered, because SimpliSafe had set `media_type = {"export"}` in `filter-direct-muxer.acs`. Changed it to `{"rtp","export"}` (patch 02). The encoder was always running.
8. **Used the right URL.** Oryx needs `rtsp://<ip>/video=video0`; `/video0` returns 400.
9. **Fixed black frames (privacy shutter).** The black picture was the motorized lens shutter. Found by pulse-testing GPIOs: GPIO105 pulse = open, GPIO104 pulse = close. Added `shutter.sh open|close|status` (see `camera-files/`).
10. **Enabled audio.** SimpliSafe had disabled every audio codec except speex in `filter-audio-source-16k.acs`. Re-enabled `aac` and `opus` (patch 04). Mic and speaker were confirmed working after all internal connectors were reseated and the case was put back together.
11. **Verified.** FFmpeg and VLC play the stream; the changes survive a real reboot and the stream starts about 20 s after boot.

---

## Repo layout

| Path | What |
|---|---|
| `SESSION_SUMMARY.md` | Full history: hardware, rooting, Wi-Fi root cause, RTSP fix, shutter |
| `tools/camcmd.py` | Run one command on the camera via its open telnet root shell |
| `tools/rtspgrab.py` | Dependency-free RTSP/RTP client that dumps raw H.264 |
| `tools/grab_frame.py` | Grab one frame with ffmpeg and print its brightness (shutter check) |
| `tools/amboot_catch.py` | Catch the amboot bootloader over UART (COM3) for root/recovery |
| `camera-files/` | Files we **added** to the camera, at their on-camera paths |
| `patches/` | Unified diffs of every stock file we **changed** on the camera |
| `images/` | Proof frames (shutter closed vs open) |
| `logs/` | Raw serial/telnet session logs from the investigation |

## Quick use (from the Windows PC)

```powershell
# Watch: VLC -> Media -> Open Network Stream -> rtsp://192.168.0.26/video=video0
ffplay -rtsp_transport tcp rtsp://192.168.0.26/video=video0

# Privacy shutter (lens cap)
python tools/camcmd.py "/opt/simplisafe/camera/bin/shutter.sh open"
python tools/camcmd.py "/opt/simplisafe/camera/bin/shutter.sh close"

# Any shell command (busybox tools need PATH set)
python tools/camcmd.py 'export PATH=/bin:/usr/bin:$PATH; uptime'
```

Set `CAM_IP` to override the default `192.168.0.26`. In Git Bash, also set `MSYS_NO_PATHCONV=1`.

## Changes on the camera

All changes live on the writable data volume (`/opt`; `/etc/oryx` is a symlink to `/opt/oryx`). The rootfs is read-only. Every changed stock file has a `.bak` of the original on the camera.

| # | File | Change | Patch | On-camera backup |
|---|---|---|---|---|
| 1 | `/opt/oryx/apps/apps_launcher.acs` | RTSP service `enable = true` | `patches/01-enable-rtsp-service.diff` | `apps_launcher.acs.bak` |
| 2 | `/opt/oryx/stream/filter/filter-direct-muxer.acs` | `media_type = {"rtp","export"}` (the real RTSP blocker) | `patches/02-enable-rtp-muxer.diff` | `filter-direct-muxer.acs.bak` |
| 3 | `/opt/simplisafe/camera/bin/applicationServices.sh` | Line 3 `telnetd -l /bin/sh &`, line 4 `wl PM 0` loop | `patches/03-telnetd-and-wifi-pm-off.diff` | `/opt/appsvc.sh.bak` (stock), `appsvc.pre-pm.bak` (before PM loop) |
| 4 | `/opt/simplisafe/camera/bin/shutter.sh` | New: privacy shutter control (GPIO105 open / GPIO104 close) | `camera-files/...` | new file |
| 5 | `/opt/oryx/stream/filter/filter-audio-source-16k.acs` | Re-enable `aac` and `opus` audio (speex kept) | `patches/04-enable-aac-opus-audio.diff` | `filter-audio-source-16k.acs.bak` |

**Re-applying after a firmware update or factory reset:** get a shell (telnet if still present, otherwise serial root via `tools/amboot_catch.py --boot-root`, then `mount -t ubifs ubi0:data /mnt`). Back up each file, then make the edits shown in the patches by hand. The camera's busybox has no `patch`, so use `sed` or `vi`. Copy `shutter.sh` in by base64 in chunks of ≤300 chars (see `SESSION_SUMMARY.md` §11), then reboot.

**Reverting:** copy each `.bak` back over its file and reboot. Delete `shutter.sh`.

## Security notes

- Telnet on port 23 gives an **unauthenticated root shell** to anyone on the LAN, and RTSP has no auth. Keep the camera on a trusted or isolated network.
- Wi-Fi profiles, certs and keys are git-ignored. The logs have the PSK redacted but do contain the SSID and MAC addresses.
- Some `.acs` config contents quoted in the patches and logs are Ambarella/SimpliSafe files marked confidential. Keep this repo private.
