# Verification notes
- Linux Python 3.12.16; standard library runtime, no network dependency.
- 17 tests pass. Re-run with `python -m unittest discover -s tests -v`.
- Chromium via local Playwright QA: real CLI server; synthetic fixture; desktop 1440×1000 (booking, reschedule, cancel, CSV download); mobile 390×844 (schedule and booking with no page overflow). Screenshot images are genuine captures.
- No production or private data; physical mobile OS, multi-user and network operation were not tested.
