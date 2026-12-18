"""Exercise the real HTTP upload, probe, preview, render and download routes."""
import json, os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

def check():
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        source=tmp/"source.mp4"
        subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","testsrc2=duration=7:size=854x480:rate=24","-f","lavfi","-i","sine=frequency=440:duration=7","-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac",str(source)],check=True)
        server=subprocess.Popen([sys.executable,"app.py"],env=os.environ|{"PORT":"0","CLIPPER_BIND":"127.0.0.1","CLIPPER_PASSWORD":""},stdout=subprocess.PIPE,text=True)
        try:
            url=server.stdout.readline().strip().split()[-1]
            def fetch(path, data=None, method=None, headers=None):
                req=urllib.request.Request(url+path,data=data,method=method,headers=headers or {})
                with urllib.request.urlopen(req,timeout=10) as response:
                    return response.status,response.read()
            def expect_error(path,status,data=None,headers=None):
                try:
                    fetch(path,data,headers=headers)
                    raise AssertionError("Unexpected success")
                except urllib.error.HTTPError as e:
                    assert e.code==status,e.code
            def wait_for(root,state):
                for _ in range(900):
                    job=json.loads(fetch(root)[1])
                    if job["state"]==state:return job
                    assert job["state"]!="error",job
                    time.sleep(.1)
                raise TimeoutError(job)
            assert b"Make the cut" in fetch("/")[1]
            expect_error("/api/jobs",403,b"x",{"Origin":"https://example.com"})
            root="/api/jobs/"+json.loads(fetch("/api/jobs?ai=0",source.read_bytes())[1])["id"]
            job=wait_for(root,"ready")
            assert job["suggestions"] and not job["hasCaptions"],job
            assert fetch(root+"/preview",headers={"Range":"bytes=0-127"})[0]==206
            expect_error(root+"/render",400,b'{"start":6,"end":100}',{"Content-Type":"application/json"})
            data=json.dumps(dict(start=1.25,end=4.5,shape="vertical",focus=.45,captions=False)).encode()
            assert fetch(root+"/render",data,headers={"Content-Type":"application/json"})[0]==202
            job=wait_for(root,"ready")
            assert job["exported"],job
            result=tmp/"clip.mp4"
            result.write_bytes(fetch(root+"/clip")[1])
            info=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_entries","stream=width,height,codec_type:format=duration","-of","json",str(result)]))
            assert any(s.get("width")==720 and s.get("height")==1280 for s in info["streams"]),info
            assert any(s.get("codec_type")=="audio" for s in info["streams"]),info
            assert abs(float(info["format"]["duration"])-3.25)<.1,info
            fetch(root,method="DELETE")
            expect_error(root,404)
            print("HTTP smoke test passed: audio-preserving 720×1280 MP4, duration",info["format"]["duration"])
        finally:
            server.terminate(); server.wait(10)
if __name__=="__main__":
    check()
