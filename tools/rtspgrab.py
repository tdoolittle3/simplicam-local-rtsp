#!/usr/bin/env python3
"""
rtspgrab.py -- dependency-free RTSP client (RTP over TCP, interleaved).

Depacketizes H.264 (single NAL, STAP-A, FU-A) into a raw Annex-B .h264 file.
Useful for proving the stream without ffmpeg/VLC; play the result with
`ffplay out.h264` or convert with `ffmpeg -i out.h264 -c copy out.mp4`.

Usage:
  python rtspgrab.py <camera-ip> <path> <out.h264> <seconds>
  python rtspgrab.py 192.168.0.26 video=video0 cap.h264 10
"""
import socket, sys, base64, re, struct, time
if len(sys.argv) != 5:
    sys.exit(__doc__)
host, path, out, secs = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
url=f"rtsp://{host}/{path}"
s=socket.create_connection((host,554),timeout=10); buf=b""; cseq=0
def req(m,u,extra=""):
    global cseq,buf; cseq+=1
    s.sendall(f"{m} {u} RTSP/1.0\r\nCSeq: {cseq}\r\nUser-Agent: pygrab\r\n{extra}\r\n".encode())
    while b"\r\n\r\n" not in buf: buf+=s.recv(65536)
    h,buf=buf.split(b"\r\n\r\n",1); h=h.decode()
    m2=re.search(r"Content-Length:\s*(\d+)",h,re.I); body=b""
    if m2:
        n=int(m2.group(1))
        while len(buf)<n: buf+=s.recv(65536)
        body,buf=buf[:n],buf[n:]
    return h,body.decode(errors="replace")
h,sdp=req("DESCRIBE",url,"Accept: application/sdp\r\n"); print(h.splitlines()[0])
sps=re.search(r"sprop-parameter-sets=([^;\s]+)",sdp).group(1).split(",")
ctrl=re.findall(r"a=control:(\S+)",sdp)[-1]
h,_=req("SETUP",ctrl,"Transport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n"); print(h.splitlines()[0])
sess=re.search(r"Session:\s*([^;\r\n]+)",h).group(1).strip()
h,_=req("PLAY",url,f"Session: {sess}\r\nRange: npt=0.000-\r\n"); print(h.splitlines()[0])
f=open(out,"wb")
for p in sps: f.write(b"\0\0\0\1"+base64.b64decode(p))
end=time.time()+secs; npk=0; nbytes=0; idr=0; fu=None
while time.time()<end:
    while len(buf)<4: buf+=s.recv(65536)
    if buf[0]!=0x24:  # RTSP message interleaved; skip to next '$'
        i=buf.find(b"$",1); buf=buf[i:] if i>0 else b""; continue
    ch,ln=buf[1],struct.unpack(">H",buf[2:4])[0]
    while len(buf)<4+ln: buf+=s.recv(65536)
    pkt,buf=buf[4:4+ln],buf[4+ln:]
    if ch!=0: continue
    cc=pkt[0]&0x0f; pl=pkt[12+4*cc:]
    if pkt[0]&0x10: xl=struct.unpack(">H",pl[2:4])[0]; pl=pl[4+4*xl:]
    npk+=1; t=pl[0]&0x1f
    if 1<=t<=23:
        f.write(b"\0\0\0\1"+pl); idr+= t==5
    elif t==24:
        i=1
        while i+2<=len(pl):
            n=struct.unpack(">H",pl[i:i+2])[0]; f.write(b"\0\0\0\1"+pl[i+2:i+2+n]); i+=2+n
    elif t==28:
        fh=pl[1]
        if fh&0x80: fu=bytearray([(pl[0]&0xe0)|(fh&0x1f)]); idr+= (fh&0x1f)==5
        if fu is not None: fu+=pl[2:]
        if fh&0x40 and fu is not None: f.write(b"\0\0\0\1"+bytes(fu)); fu=None
    nbytes+=len(pl)
f.close()
try: s.sendall(f"TEARDOWN {url} RTSP/1.0\r\nCSeq: 99\r\nSession: {sess}\r\n\r\n".encode()); s.close()
except Exception: pass
print(f"packets={npk} payload_bytes={nbytes} idr_frames={idr} secs={secs}")
