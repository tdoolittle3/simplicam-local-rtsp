# SimpliCam Root & RTSP — Session Summary

_Date: 2026-11-21 → 2026-11-22_ · **Status: RTSP working** — see README.md

Goal: get a usable **RTSP video stream** out of a SimpliSafe **SimpliCam** by rooting it over its UART, then reaching it over the network.

---

## 1. The camera

Identified from the serial boot log:

| Item | Value |
|---|---|
| SoC / board | **Ambarella S2L** — "S2LM SS001 Board" |
| OS | Linux **3.10.104**, Ambarella Flexible Linux 2.5.0 (systemd) |
| Image sensor | OmniVision **OV2732** (1080p) |
| Wi‑Fi | Broadcom **BCM43362** (AP6181 module), 2.4 GHz only |
| Storage / RAM | 256 MB Toshiba NAND (8 partitions) / 110 MB RAM |
| Middleware | Ambarella **Oryx** media framework + SimpliSafe app in `/opt/simplisafe` |
| wlan0 MAC | `08:fb:ea:5f:72:1d` |

---

## 2. Hardware / serial access

- UART pads **GND / RX / TX** soldered to an **FTDI FT232R** USB‑UART dongle (USB ID `0403:6001`).
- FTDI VCP driver installed on Windows → **COM3**.
- Serial settings: **115200 8N1**, no flow control. (Dongle jumper on 3.3 V; VCC left unconnected.)

---

## 3. Getting root (repeatable, non‑persistent)

1. Spam Enter over serial during power‑on to interrupt the **Ambarella amboot** bootloader (no password set).
2. Boot a one‑time root shell by overriding the kernel command line:
   ```
   boot console=ttyS0 ubi.mtd=lnx root=ubi0:rootfs ro rootfstype=ubifs init=/bin/sh
   ```
   → drops straight to a root `/ #` prompt. Nothing written to flash; a normal power‑cycle returns to stock.

**Flash layout notes**
- rootfs = `ubi0:rootfs` (volume 0), mounted **read‑only and full** (can't add files).
- `/opt` = **data volume** `ubi0:data` (`/dev/ubi0_1`) — **writable**; this is where all our edits live.
- In `init=/bin/sh` mode, mount it manually: `mount -t ubifs ubi0:data /mnt`.

---

## 4. What we changed on the camera (all persistent, all backed up)

Diffs for every changed file are in `patches/`, and added files are in `camera-files/`. See README.md for the table.

### a) Enabled the RTSP server ✅
- SimpliSafe had **disabled** it in `/opt/oryx/apps/apps_launcher.acs` (`enable = false`, comment `DHOLIGAN 013117 - Disable RTSP server`).
- Changed to `enable = true`. Port **554** now listens at boot. `rtsp_server.acs` has no auth and streams `video0`–`video3`.
- Backup: `apps_launcher.acs.bak`. Patch: `patches/01-enable-rtsp-service.diff`.

### b) Enabled the RTP muxer (the real RTSP blocker) ✅
- See §10. Changed `/opt/oryx/stream/filter/filter-direct-muxer.acs` to `media_type = {"rtp", "export"}`.
- Backup: `filter-direct-muxer.acs.bak`. Patch: `patches/02-enable-rtp-muxer.diff`.

### c) telnetd at boot ✅
- Line 3 of `/opt/simplisafe/camera/bin/applicationServices.sh`: `/usr/sbin/telnetd -l /bin/sh &` gives an instant, unauthenticated root shell on port 23 (all interfaces, incl. `usb0`).
- Stock backup: `/opt/appsvc.sh.bak`. Patch: `patches/03-telnetd-and-wifi-pm-off.diff`.

### d) Wi-Fi radio power-save forced off ✅
- NM `powersave=2` did **not** stop driver power-save (`wl PM 2` caused about 220 ms pings).
- Line 4 of `applicationServices.sh` runs a loop: `wl PM 0` every 30 s. Verified PM=0 after a real reboot. Backup taken before this edit: `appsvc.pre-pm.bak`.

### e) Privacy shutter control script ✅
- New `/opt/simplisafe/camera/bin/shutter.sh` (see §11).

---

## 5. The RTSP "listens but won't answer" finding (superseded by §10)

With RTSP enabled, port 554 accepted TCP but never replied. The first guess was that the camera is unprovisioned so the encoder never starts. **That was wrong:** the encoder always runs. The cause was the SimpliSafe "export only" muxer patch, fixed in §10.

---

## 6. The Wi-Fi saga (resolved)

Wi-Fi associated, then kept failing the WPA2 4-way handshake (`reason=15`). Ruled out in turn: power-save, 21 duplicate NM profiles (re-created by the Cirrent provisioning agent), router MAC blocking, stale NM state, and a wrong PSK (hash matched the June 2023 backup).

**Root cause (2026-11-22):** the **antenna lead on the AP6181 module was disconnected**, most likely knocked loose when the case was opened for UART soldering. The camera saw the AP at -85..-88 dBm at 1 Mbps. After reconnecting it: **-49 dBm, 65 Mbps**, 0 excessive retries.

**Remaining issue (not changed, by choice):** the router's 2.4 GHz **channel 11 is about 95% busy**, so pings vary from 24 to 255 ms. Moving to ch1/ch6 would help. The router has not been touched.

Security is plain WPA2-PSK/CCMP with no PMF, which works with the 2013-era BCM43362. The temporary NETGEAR-Guest test profile has since been removed, and the camera is back on **NETGEAR77**.

---

## 7. USB path (not needed now)

The micro-USB cable tried on the PC was charge-only. The firmware exposes a USB-Ethernet gadget (`usb0`), and telnetd listens there too, so a data cable (or the Linux box **ladybird**) is a fallback way in if Wi-Fi fails.

---

## 8. Current state (2026-11-22)

**Working:**
- ✅ RTSP stream `rtsp://192.168.0.26/video=video0` (H.264 1080p20), starts at boot. Verified with FFmpeg and VLC.
- ✅ Privacy shutter control: `shutter.sh open|close|status`. It's manual and nothing moves it at boot.
- ✅ telnet root shell on port 23 at boot.
- ✅ Wi-Fi solid at -49 dBm, with power-save forced off.
- ✅ Root via bootloader over serial (COM3) as a recovery path.

**Backups on the camera:** `apps_launcher.acs.bak`, `filter-direct-muxer.acs.bak`, `/opt/appsvc.sh.bak` (stock), `appsvc.pre-pm.bak`, `/opt/NETGEAR77.bak`, `/opt/NETGEAR77.disabled`.

**Known quirks:**
- Cirrent keeps re-creating duplicate `NETGEAR77` NM profiles (12 present right now). They're harmless so far and were left alone.
- `ss001_camera` can still move the shutter on its own (cloud/boot events).
- A SimpliSafe firmware update could revert the `/opt` edits.

---

## 9. Next steps

1. **Long-term server on ladybird:** have one server pull the stream and restream or record it (the camera allows 5 RTSP clients max). Use RTSP over TCP.
2. *Optional:* enable a low-res substream (source buffer 1, 320x240) via `/etc/oryx/video/stream_cfg.acs`. Untested.
3. *Optional:* move the router's 2.4 GHz off channel 11 (ch1/ch6, 20 MHz).
4. *Optional:* stop `ss001_camera` from moving the shutter on its own.
5. *Security:* telnet is an open root shell on the LAN. Consider restricting it once the setup is final (it's also the main way in, so keep the serial recovery path working).

---

## Quick reference

- Serial: **COM3 @ 115200 8N1**
- Bootloader root: `boot console=ttyS0 ubi.mtd=lnx root=ubi0:rootfs ro rootfstype=ubifs init=/bin/sh`
- Mount data vol: `mount -t ubifs ubi0:data /mnt`
- Camera wlan0 MAC: `08:fb:ea:5f:72:1d`
- RTSP URL: `rtsp://192.168.0.26/video=video0` (no auth; plain `/video0` is rejected with 400)
- Config files (on data vol): `/opt/oryx/apps/apps_launcher.acs`, `/opt/oryx/stream/filter/filter-direct-muxer.acs`, `/opt/simplisafe/camera/bin/applicationServices.sh`, `/opt/simplisafe/camera/bin/shutter.sh`, `/opt/simplisafe/system-connections/`
- Telnet root shell: port 23, no login (`python tools/camcmd.py '<cmd>'`)
- Serial recovery: `python tools/amboot_catch.py --boot-root`

---

## 10. RTSP stream WORKING ✅ (2026-11-22)

**URL:** `rtsp://192.168.0.26/video=video0` (no auth). Oryx needs the `video=<name>` form. `/video0` returns `400 Invalid URL suffix`. `/stream0` also works and maps to `video=video0,audio=aac`.

**Verified from this PC with FFmpeg** (installed via `winget install Gyan.FFmpeg`):
- `ffprobe`: H.264 Main, 1920x1080, yuvj420p, 20 fps.
- 10 s decode with `ffmpeg -rtsp_transport tcp -i <url> -f null -`: 201 frames, no errors.
- Proof frames: `images/frame_shutter_closed.jpg` (privacy shutter closed, so black) and `images/frame_shutter_open.jpg` (shutter open, clear 1080p image). See §11. **VLC** confirmed playing the stream too.
- `tools/rtspgrab.py` is a dependency-free Python RTSP/RTP-over-TCP client that dumps raw Annex-B H.264. Usage: `python tools/rtspgrab.py 192.168.0.26 video=video0 out.h264 10`.

**Root cause / the actual blocker:** the encoder was always running (`/var/log/ambarella.log`: Stream[0] H.264 1920x1080 encoding). But SimpliSafe had patched `/opt/oryx/stream/filter/filter-direct-muxer.acs` with a second `media_type = {"export"}` line (comment `DHOLIGAN 011817`). That overrides `{"rtp"}`, so the RTP muxer never loaded and `rtsp_svc` accepted TCP connections and closed them without replying. The earlier "unprovisioned camera / no encoder" hypothesis was wrong.

**Fix (persistent, backed up):**
- `cp -p filter-direct-muxer.acs filter-direct-muxer.acs.bak` (original is kept).
- Commented out `media_type = {"export"}` and enabled `media_type = {"rtp", "export"}`. The export plugin stays, so ss001_camera keeps its feed.
- Rebooted. RTSP came up on its own and answered DESCRIBE about 20 s after boot. **Starts at boot automatically**; no extra script needed.
- Revert: `cp -p /opt/oryx/stream/filter/filter-direct-muxer.acs.bak /opt/oryx/stream/filter/filter-direct-muxer.acs` and reboot.

**Notes for the long-term server (ladybird):**
- Only stream 0 (1080p) is enabled. Streams 1–3 are off, so there is no substream yet. Source buffer 1 (320x240) exists and could feed one through `/etc/oryx/video/stream_cfg.acs` (untested).
- About 1.5 Mbps. `max_client_num = 5` in `rtsp_server.acs`, so let one server pull the stream and restream it.
- Use `-rtsp_transport tcp` (or equivalent) given the congested ch11 Wi-Fi.
- A SimpliSafe firmware update could revert any of these /opt edits. Re-apply from this file.

---

## 11. Privacy shutter (lens cap) control ✅ (2026-11-22)

The black frames were the motorized privacy shutter, which was closed. SimpliSafe's `ss001_camera` drives it (`openPrivacyShutter` / `closePrivacyShutter`, triggered by a cloud `ShutterControl` SHUTTER_OPEN/CLOSE message) by writing sysfs GPIOs. Found by pulse-testing and measuring frame brightness:

| GPIO | Function |
|---|---|
| **105** | **Open**: pulse high about 0.5 s, then low |
| **104** | **Close**: pulse high about 0.5 s, then low |
| 99 (input) | Does **not** reflect shutter position (stayed 0 either way) |

Verified repeatedly: closed gives mean luma about 12, open gives about 105–115.

**Control script on the camera:** `/opt/simplisafe/camera/bin/shutter.sh open|close|status` (repo copy: `camera-files/opt/simplisafe/camera/bin/shutter.sh`). There's no position sensor, so `status` only reports the last command sent by the script (`/tmp/shutter_state`, cleared on reboot; "unknown" until first use).

**From this PC:**
```
python tools/camcmd.py "/opt/simplisafe/camera/bin/shutter.sh open"
python tools/camcmd.py "/opt/simplisafe/camera/bin/shutter.sh close"
```
(`tools/camcmd.py` = the telnet helper. In Git Bash, prefix with `MSYS_NO_PATHCONV=1`.)

**Caveats:**
- ss001_camera can still move the shutter on its own (the "doing it on its own" behaviour), e.g. on boot or connection events. Nothing was changed to stop that. The script doesn't run at boot (you chose to keep it manual), so the shutter's state after reboot is whatever the app leaves it in.
- Never drive 104 and 105 high together. The script always sets the opposite pin low first.

---

## 12. Audio ✅ (2026-11-22)

- The RTSP stream had no audio because SimpliSafe (`DHOLIGAN 012417`) disabled every codec except `speex` in `/opt/oryx/stream/filter/filter-audio-source-16k.acs`, while `rtsp_server.acs` asks for `aac`.
- Re-enabled `"aac"` and `"opus"` (speex kept). Backup: `filter-audio-source-16k.acs.bak`. Patch: `patches/04-enable-aac-opus-audio.diff`. Survives reboot.
- URLs: `rtsp://192.168.0.26/video=video0,audio=aac` (AAC 16 kHz mono) or `...,audio=opus` (Opus 48 kHz stereo). Plain `video=video0` stays video-only.
- Hardware: after all internal connectors were reseated and the case reassembled, the speaker noise test read about -12 dB mean / -3 dB peak against a quiet-room floor of about -65 dB, so the mic (WM8974 codec) and speaker both work. `aplay` plays through the speaker.
