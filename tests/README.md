# Tests

Run `python3 -m unittest discover -s tests -v` and `python3 tests/smoke.py` from the repository root.
The smoke test spins up an ephemeral localhost server, generates a short source with FFmpeg, and validates upload, trim, crop, download and removal over HTTP.

The optional Playwright test (`tests/browser.cjs`) takes a running app and a short source video with audio via `TEST_VIDEO`. Install Playwright and its Chromium browser in the test environment, then run `node tests/browser.cjs`. The default application URL is `http://127.0.0.1:8765`; override with `CLIPPER_URL` if needed. Set `CHROMIUM` only to use an installed binary.
