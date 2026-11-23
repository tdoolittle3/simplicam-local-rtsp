#!/usr/bin/env python3
"""
grab_frame.py -- grab one frame from the SimpliCam RTSP stream and report its brightness.

Handy for checking the privacy shutter: closed is about luma 12, open is about 100+.

Usage:
  python grab_frame.py                 # print mean luma only
  python grab_frame.py out.jpg         # also save the frame

Needs ffmpeg on PATH (winget install Gyan.FFmpeg) and Pillow (pip install pillow).
Camera IP defaults to 192.168.0.26; override with CAM_IP.
"""
import io, os, shutil, subprocess, sys
from PIL import Image, ImageStat

ff = shutil.which("ffmpeg") or sys.exit("ffmpeg not found on PATH (open a new terminal after installing)")
url = "rtsp://%s/video=video0" % os.environ.get("CAM_IP", "192.168.0.26")
out = subprocess.run([ff, "-v", "error", "-rtsp_transport", "tcp", "-i", url,
                      "-frames:v", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                     capture_output=True, timeout=30).stdout
if not out:
    sys.exit("no frame received from " + url)
im = Image.open(io.BytesIO(out))
if len(sys.argv) > 1:
    im.save(sys.argv[1])
# Skip the top band so the white "SimpliSafe" overlay doesn't skew the reading.
w, h = im.size
print("mean_luma=%.1f" % ImageStat.Stat(im.convert("L").crop((0, h // 7, w, h))).mean[0])
