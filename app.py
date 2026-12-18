"""Clipper: a single-user browser editor for local or private-host use."""
import base64
import hmac
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

BASE = Path(__file__).resolve().parent
WEB = BASE / "web"
INPUT_OPTS = ["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm,avi,mpegts,mpeg,flv"]
FORMATS = {"vertical": (720, 1280), "square": (720, 720), "wide": (1280, 720)}
MAX_UPLOAD = 512 * 1024**2
MAX_DURATION = 2 * 3600
MAX_RENDER = 180
PASSWORD = os.environ.get("CLIPPER_PASSWORD", "")
HOST = os.environ.get("CLIPPER_BIND", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8765"))
MODEL_NAME = os.environ.get("CLIPPER_WHISPER_MODEL", "base")
POOL = ThreadPoolExecutor(max_workers=1)
LOCK = threading.RLock()
JOBS = {}
MODEL = None
STORE = None

class BadRequest(Exception):
    pass

def run(*args, cwd=None, timeout=900):
    out = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if out.returncode:
        raise RuntimeError("Media processing failed. Try a standard MP4 or WebM file.")
    return out.stdout

def probe(file):
    meta = json.loads(run("ffprobe", "-v", "error", *INPUT_OPTS,
                          "-show_entries", "format=duration:stream=codec_type:stream_disposition=attached_pic",
                          "-of", "json", str(file), timeout=60))
    duration = float(meta["format"]["duration"])
    streams = meta.get("streams", [])
    if not math.isfinite(duration) or not .25 <= duration <= MAX_DURATION:
        raise BadRequest("Video must be between 0.25 seconds and 2 hours.")
    if not any(s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic") for s in streams):
        raise BadRequest("The file does not contain video.")
    return duration, any(s.get("codec_type") == "audio" for s in streams)

def suggest(duration, transcript, length=35):
    """Rank dense, self-contained speech windows; otherwise offer evenly spaced cuts."""
    if not transcript:
        length = min(length, duration)
        return [{"start": round((duration-length)*v, 3), "end": round((duration-length)*v+length, 3),
                 "label": name, "reason": "Evenly spaced preview; no transcript"}
                for v, name in ([(0, "Opening")] if duration <= length+3 else
                                [(0, "Opening"), (.5, "Middle"), (1, "Closing")])]
    cues = re.compile(r"\b(how|why|because|first|best|biggest|mistake|tip|secret|here.s|never|always)\b", re.I)
    candidates = []
    for i, first in enumerate(transcript):
        start = max(0., first[0]-.18)
        lines = [first]
        j = i+1
        while j < len(transcript) and transcript[j][1]-start <= length:
            lines.append(transcript[j]); j += 1
        end = min(duration, lines[-1][1]+.25, start+length)
        text = " ".join(t for _, _, t in lines)
        speech = sum(max(0, min(e,end)-max(s,start)) for s,e,_ in lines)
        size = max(1, end-start)
        score = min(speech/size, 1)*2 + min(size/length, 1)*2 + min(len(cues.findall(text)), 4)*.45
        if text.rstrip().endswith((".", "!", "?")):
            score += .3
        if size >= min(8, duration*.5):
            candidates.append((score,start,end,first[2]))
    best = []
    for _, start, end, line in sorted(candidates, reverse=True):
        if all(max(0, min(end,x["end"])-max(start,x["start"])) <= (end-start)*.3 for x in best):
            label = line.strip()
            best.append({"start": round(start,3), "end": round(end,3),
                         "label": label[:63]+("…" if len(label)>63 else ""), "reason": "Speech-based highlight"})
        if len(best) == 4:
            break
    return best or suggest(duration, [])

def clock(seconds):
    ms = max(0, round(seconds*1000))
    h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

def srt_rows(transcript, start, end):
    rows = []
    for a,b,text in transcript:
        lo, hi = max(a,start), min(b,end)
        text = re.sub(r"[\x00-\x1f<>]", " ", text).strip()
        if hi-lo > .05 and text:
            rows.append(f"{len(rows)+1}\n{clock(lo-start)} --> {clock(hi-start)}\n{text}\n")
    return "\n".join(rows)

def change(job, **attrs):
    with LOCK:
        job.update(attrs)

def prepare(job, transcribe):
    global MODEL
    folder = job["folder"]
    try:
        duration, has_audio = probe(folder/"input")
        change(job, duration=round(duration, 3), note="Preparing a seekable preview…")
        run("ffmpeg","-nostdin","-hide_banner","-v","error","-y",*INPUT_OPTS,"-i","input",
            "-map","0:V:0","-map","0:a:0?","-sn","-dn","-map_metadata","-1",
            "-vf","scale=w='min(960,iw)':h='min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
            "-c:v","libx264","-preset","ultrafast","-crf","26","-pix_fmt","yuv420p",
            "-c:a","aac","-movflags","+faststart","preview.mp4",cwd=folder,timeout=1800)
        transcript = []
        note = "Ready. Choose a suggested cut or mark your own."
        if transcribe and has_audio:
            try:
                change(job, note="Transcribing speech locally. The first run may download the model…")
                from faster_whisper import WhisperModel
                if MODEL is None:
                    MODEL = WhisperModel(MODEL_NAME, device="cpu", compute_type="int8")
                segs, _ = MODEL.transcribe(str(folder/"preview.mp4"), vad_filter=True, beam_size=3, word_timestamps=True)
                for s in segs:
                    words = s.words or []
                    batch = []
                    for word in words:
                        batch.append(word)
                        line = "".join(w.word for w in batch).strip()
                        if len(line)>=39 or word.end-batch[0].start>=3 or line.endswith((".", "!", "?")):
                            transcript.append((batch[0].start,word.end,line)); batch=[]
                    if batch:
                        transcript.append((batch[0].start,batch[-1].end,"".join(w.word for w in batch).strip()))
                if not transcript:
                    note = "No clear speech detected. Showing time-based cuts."
            except Exception:
                transcript = []
                note = "Transcription unavailable. Install the optional AI dependencies and allow the first model download."
        elif transcribe:
            note = "This file has no audio; showing time-based cuts."
        change(job, state="ready", note=note, transcript=transcript,
               suggestions=suggest(duration,transcript))
    except (RuntimeError,BadRequest,KeyError,ValueError,subprocess.TimeoutExpired,OSError) as e:
        change(job,state="error",note=str(e) if isinstance(e,(RuntimeError,BadRequest)) else "Could not read or prepare this video.")

def render(job, start, end, shape, focus, captions):
    folder = job["folder"]
    w,h = FORMATS[shape]
    filters = (f"scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2,"
               f"crop={w}:{h}:(iw-ow)*{focus:.4f}:(ih-oh)/2,setsar=1")
    try:
        (folder/"captions.srt").unlink(missing_ok=True)
        if captions:
            content = srt_rows(job["transcript"], start,end)
            if content:
                (folder/"captions.srt").write_text(content,encoding="utf-8")
                filters += ",subtitles=captions.srt:force_style='FontName=DejaVu Sans,FontSize=18,Bold=1,Outline=2,Shadow=0,MarginV=32'"
        run("ffmpeg","-nostdin","-hide_banner","-v","error","-y","-ss",f"{start:.3f}",
            *INPUT_OPTS,"-i","input","-t",f"{end-start:.3f}","-map","0:V:0","-map","0:a:0?",
            "-sn","-dn","-map_metadata","-1","-vf",filters,"-c:v","libx264","-preset","veryfast",
            "-crf","20","-pix_fmt","yuv420p","-c:a","aac","-b:a","160k",
            "-movflags","+faststart","rendering.mp4",cwd=folder)
        (folder/"rendering.mp4").replace(folder/"clip.mp4")
        change(job,state="ready",note="MP4 ready to download.",exported=True,exported_captions=(folder/"captions.srt").is_file())
    except (RuntimeError,subprocess.TimeoutExpired,OSError):
        change(job,state="ready",note="Export failed. Try a shorter range or turn off captions.",exported=False)

def number(data,key):
    value = data.get(key)
    if isinstance(value,bool) or not isinstance(value,(float,int)) or not math.isfinite(value):
        raise BadRequest(f"Invalid {key}.")
    return float(value)

def validate(data,duration):
    start,end,focus = (number(data,k) for k in ("start","end","focus"))
    shape = data.get("shape")
    if not isinstance(shape,str) or shape not in FORMATS or not 0<=focus<=1:
        raise BadRequest("Choose a valid crop format and position.")
    if not (0<=start<end<=duration+.001 and .25<=end-start<=MAX_RENDER):
        raise BadRequest("Choose a clip between 0.25 seconds and 3 minutes within the video.")
    return start,min(end,duration),shape,focus,data.get("captions") is True

class Handler(BaseHTTPRequestHandler):
    server_version = "Clipper"
    def setup(self):
        super().setup()
        self.connection.settimeout(120)
    def end_headers(self):
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self'; media-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        super().end_headers()
    def log_message(self, *_):
        pass
    def authorized(self, write=False):
        host = self.headers.get("Host","")
        if HOST in ("127.0.0.1","localhost","::1") and not PASSWORD and not re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::\d+)?",host,re.I):
            self.reply({"error":"Invalid host."},403); return False
        if PASSWORD:
            expect = "Basic "+base64.b64encode(("clipper:"+PASSWORD).encode()).decode()
            if not hmac.compare_digest(self.headers.get("Authorization","").encode(),expect.encode()):
                self.send_response(401); self.send_header("WWW-Authenticate",'Basic realm="Clipper", charset="UTF-8"')
                self.send_header("Content-Length","0"); self.end_headers(); return False
        if write:
            origin = self.headers.get("Origin")
            if self.headers.get("Sec-Fetch-Site") in ("cross-site","same-site") or (origin and urlsplit(origin).netloc.lower()!=host.lower()):
                self.reply({"error":"Cross-origin requests are not allowed."},403); return False
        return True
    def reply(self,obj,code=200):
        data=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(data))); self.end_headers(); self.wfile.write(data)
    def stream(self,path,mime,attachment=False,handle=None):
        if handle is None:
            with path.open("rb") as handle:
                return self.stream(path,mime,attachment,handle)
        size=os.fstat(handle.fileno()).st_size
        lo,hi=0,size-1
        range_header=self.headers.get("Range")
        if range_header:
            match=re.fullmatch(r"bytes=(\d*)-(\d*)",range_header)
            if match and (match[1] or match[2]):
                if match[1]:
                    lo=int(match[1]); hi=min(hi,int(match[2])) if match[2] else hi
                else:
                    lo=max(0,size-int(match[2]))
            if not match or not (match[1] or match[2]) or lo>hi:
                self.send_response(416); self.send_header("Content-Range",f"bytes */{size}")
                self.send_header("Content-Length","0"); self.end_headers(); return
        self.send_response(206 if range_header else 200)
        self.send_header("Content-Type",mime); self.send_header("Content-Length",str(hi-lo+1))
        self.send_header("Accept-Ranges","bytes")
        if range_header: self.send_header("Content-Range",f"bytes {lo}-{hi}/{size}")
        if attachment: self.send_header("Content-Disposition",f'attachment; filename="{path.name}"')
        self.end_headers()
        handle.seek(lo)
        remaining=hi-lo+1
        while remaining:
            buf=handle.read(min(remaining,1024**2))
            if not buf: break
            self.wfile.write(buf); remaining-=len(buf)
    def fetch_job(self, token):
        with LOCK:
            return JOBS.get(token)
    def do_GET(self):
        if not self.authorized(): return
        path=urlsplit(self.path).path
        static={"/":("index.html","text/html; charset=utf-8"),"/style.css":("style.css","text/css"),
                "/app.js":("app.js","text/javascript")}
        if path in static:
            file,mime=static[path]
            try: return self.stream(WEB/file,mime)
            except (BrokenPipeError,ConnectionResetError): return
        match=re.fullmatch(r"/api/jobs/([a-f0-9]{32})(?:/(preview|clip|captions))?",path)
        job=self.fetch_job(match[1]) if match else None
        if not job: return self.reply({"error":"Not found."},404)
        mode=match[2]
        if not mode:
            with LOCK:
                status={k:v for k,v in job.items() if k not in {"folder","transcript"}}
                status["hasCaptions"]=bool(job["transcript"])
            return self.reply(status)
        file=job["folder"]/{"preview":"preview.mp4","clip":"clip.mp4","captions":"captions.srt"}[mode]
        with LOCK:
            allowed=(mode=="preview" and job["state"] in ("ready","rendering")) or (mode!="preview" and job["exported"])
            try:
                handle=file.open("rb") if allowed else None
            except OSError:
                handle=None
        if handle is None: return self.reply({"error":"File not available yet."},404)
        try:
            with handle:
                return self.stream(file,"text/plain; charset=utf-8" if mode=="captions" else "video/mp4",mode!="preview",handle)
        except (BrokenPipeError,ConnectionResetError): return
    def do_POST(self):
        if not self.authorized(write=True): return
        path=urlsplit(self.path)
        try:
            size=int(self.headers.get("Content-Length","0"))
            if self.headers.get("Transfer-Encoding"): raise BadRequest("Content-Length is required.")
            if path.path=="/api/jobs":
                if not 0<size<=MAX_UPLOAD: raise BadRequest("Choose a video up to 512 MiB.")
                token=secrets.token_hex(16)
                folder=STORE/token
                with LOCK:
                    if len(JOBS)>=4: return self.reply({"error":"Remove an existing project before uploading another."},409)
                    folder.mkdir()
                    job={"folder":folder,"state":"uploading","note":"Receiving file…","transcript":[],"exported":False}
                    JOBS[token]=job
                try:
                    with (folder/"input").open("wb") as out:
                        remaining=size
                        while remaining:
                            part=self.rfile.read(min(remaining,1024**2))
                            if not part: raise BadRequest("Upload was interrupted.")
                            out.write(part); remaining-=len(part)
                    change(job,state="processing",note="Checking the video…")
                    POOL.submit(prepare,job,path.query=="ai=1")
                except (BadRequest,OSError):
                    with LOCK: JOBS.pop(token,None)
                    shutil.rmtree(folder,ignore_errors=True); raise
                return self.reply({"id":token},202)
            match=re.fullmatch(r"/api/jobs/([a-f0-9]{32})/render",path.path)
            job=self.fetch_job(match[1]) if match else None
            if not job: return self.reply({"error":"Not found."},404)
            if not 0<size<=4096 or self.headers.get_content_type()!="application/json":
                raise BadRequest("Expected a small JSON render request.")
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict): raise BadRequest("Expected a JSON object.")
            with LOCK:
                if JOBS.get(match[1]) is not job or job["state"]!="ready":
                    return self.reply({"error":"The video is not ready to export."},409)
                params=validate(data,job["duration"])
                change(job,state="rendering",note="Rendering the MP4…",exported=False,exported_captions=False)
                POOL.submit(render,job,*params)
            return self.reply({"ok":True},202)
        except (BadRequest,ValueError,OSError) as e:
            try: return self.reply({"error":str(e) if isinstance(e,BadRequest) else "Invalid or interrupted request."},400)
            except OSError: return
    def do_DELETE(self):
        if not self.authorized(write=True): return
        path=urlsplit(self.path).path
        match=re.fullmatch(r"/api/jobs/([a-f0-9]{32})",path)
        with LOCK:
            job=JOBS.get(match[1]) if match else None
            if not job: return self.reply({"ok":True})
            if job["state"] not in ("ready","error"):
                return self.reply({"error":"Wait for the current task to finish before removing it."},409)
            JOBS.pop(match[1])
        shutil.rmtree(job["folder"],ignore_errors=True)
        return self.reply({"ok":True})

def main():
    global STORE
    if HOST not in {"127.0.0.1","localhost"} and len(PASSWORD)<16:
        raise SystemExit("Set CLIPPER_PASSWORD (at least 16 characters) before binding beyond localhost.")
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise SystemExit("FFmpeg and FFprobe are required on your PATH.")
    with tempfile.TemporaryDirectory(prefix="clipper-") as directory:
        STORE=Path(directory)
        server=ThreadingHTTPServer((HOST,PORT),Handler)
        print(f"Clipper is listening on http://{HOST}:{server.server_port}",flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally: server.server_close(); POOL.shutdown(cancel_futures=True)

if __name__=="__main__":
    main()
