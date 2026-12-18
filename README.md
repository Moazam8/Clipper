# Clipper Studio

An independent, single-user browser editor for Windows and other PCs. Prepare a video, choose a suggested short or mark your own start and end, crop to 9:16, 1:1 or 16:9, and download an MP4. Optional local Whisper generates speech captions and improves the clip suggestions. No OpusClip account, API key, proprietary code, or REA component is used.

## Run on Windows

1. Install [Python 3.10+](https://www.python.org/downloads/windows/) and [FFmpeg](https://ffmpeg.org/download.html), with both `ffmpeg` and `ffprobe` on your PATH. Use a build with `libx264` and, for captions, `libass`.
2. Double-click **Start-Clipper.cmd**, or run `py -3 app.py` in this folder.
3. Open [http://127.0.0.1:8765](http://127.0.0.1:8765) in Edge or Chrome. Choose a video, click **Prepare video**, choose your cut, then click **Render MP4**. Keep the console open while you work.

On macOS or Linux, use `python3 app.py` with the same media dependencies installed.

### Optional local AI

In the app folder run `py -3 -m pip install -r requirements-ai.txt` (or `python3 -m pip install -r requirements-ai.txt`), restart Clipper, and check **Transcribe with local Whisper** before preparing your video. The first transcription downloads the model from Hugging Face; it is cached for later use. Transcription runs on the machine hosting the app and does not send video to a third-party AI service. Caption segments are generated from the transcript, and the app ranks candidate cuts by speech density, phrasing and sentence boundaries. It does not score virality or follow moving subjects. Check caption accuracy before publishing. If AI is not installed or the video has no speech, suggestions are spaced by time.

### Private online hosting

This is a Python application, not a static GitHub Pages website. For access away from your PC, run behind a private tunnel/VPN or on a trusted host behind a reverse proxy that terminates HTTPS. Never expose the raw HTTP port on the public internet. The server is designed for one trusted user, not as a multi-tenant upload service. The reverse proxy must preserve the original Host header and allow video uploads up to 512 MiB.

```sh
docker build -t clipper .
# Add --build-arg WITH_AI=1 to install optional transcription in the container.
# Export CLIPPER_PASSWORD securely in the current shell first (at least 16 characters).
docker run --rm -p 127.0.0.1:8765:8765 -e CLIPPER_PASSWORD clipper
```

Sign in with username `clipper` and your chosen password. With optional AI in Docker, persist `/home/clipper/.cache/huggingface` if you want to reuse the downloaded model across container replacements. Hosted video processing and temporary files live on that host, not on the browser device.

Uploads: up to 512 MiB, two hours, and four active projects. Exports: up to three minutes per cut. Projects are temporary; download your exports before shutting down the server. Use **Remove current video** before moving to the next project. Online platform URL imports, automatic speaker tracking, and social publishing are not included.

## Import the bundled commit into GitHub

The download includes `Clipper.git.bundle` alongside the `Clipper-Studio/` folder. To keep existing repo history intact, clone your destination while signed in. Run these commands from the directory that contains the extracted bundle:

```sh
git clone https://github.com/Moazam8/Clipper.git Clipper-repo
cd Clipper-repo
git fetch ../Clipper.git.bundle clipper-studio
```

If the destination already has commits:
```sh
git switch -c clipper-studio
git cherry-pick FETCH_HEAD
git push -u origin clipper-studio
```

If it is empty:
```sh
git switch -c clipper-studio FETCH_HEAD
git push -u origin clipper-studio
```

This pushes a separate branch and does not force-push or replace the default branch.
