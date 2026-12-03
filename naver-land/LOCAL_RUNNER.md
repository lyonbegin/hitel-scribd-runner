# Naver Land local browser / PC runner
This is a manual, authorized-use collector. The previous hosted runner had
connection errors; this code does not change IP, attempt to evade restrictions,
or automatically replay internal API calls. If the service denies access or
the UI cannot be validated, stop. Use permitted data and access methods.

## Files
- local_browser.py: connect to independently launched Chrome via localhost CDP;
  use visible UI actions and capture response bodies produced by the page.
- capture_store.py: existing ID deduplication, details, export.
- start_chrome.ps1: independent Chrome on localhost port 9777, separate profile.
- local_config.example.json: deliberately incomplete: actual UI selectors have
  not been verified. Do not enable it until the site allows the intended use.
- local_runner.workflow.yml: inactive workflow template for a dedicated private
  repository, not a remotely executable workflow on the public repository.
- test_logic.py: offline fake-page test.
- test_local_browser.py: browser fixture test, every request is intercepted;
  optional CHROME_EXECUTABLE can point to an installed Chromium executable.

## First run
Start Chrome in the signed-in interactive Windows desktop. Open precisely one
Naver Land tab and verify that it works. Keep debug port on localhost.
Install Playwright Python in the runner's local Python environment.
```powershell
py -3 -m pip install playwright
.\naver-land\start_chrome.ps1
py -3 naver-land/local_browser.py --port 9777 --inspect
```
Inspect executes read-only JavaScript in Chrome and lists visible controls.
Build a local config at %USERPROFILE%\HITEL-NaverLand\config.json using verified
selectors. Each step has op (click/fill/press), selector and (for fill/press)
value; templates accept {region}, {property_type}, {trade_type}, and
detail actions also accept {article_no}. The last search action must cause a
list response. Detail open must cause its matching detail response. The next
page action must cause a new list response. Supply detail_close if needed.
If the site updates results several times per gesture, validate correlation
before enabling collection; current code matches the observed endpoint only.
Region list is operator supplied, not an automatically fetched administrative
district index. If the region/type controls cannot be found, stop rather than
guess. Run one combination first, then inspect results.

```powershell
py -3 naver-land/local_browser.py --config "$env:USERPROFILE/HITEL-NaverLand/config.json" --limit 1
```
Results stay in %USERPROFILE%\HITEL-NaverLand:
ajax.jsonl (request URL with sensitive keys redacted, method, JSON payload,
response, timestamp), progress.jsonl (completion by search combination),
articles.sqlite, articles.csv. A repeated run rebuilds/reconciles the database
from the journal and skips completed combinations and already captured details.
A page limit or error leaves the combination incomplete. No headers or cookies
are collected; raw records are not uploaded. Do not publish personal data.

Use a dedicated private repository and an interactive runner with label
naver-land. Put the workflow template in .github/workflows only in that
repository. No scheduled trigger. Existing public runner should not be
reconfigured solely for this task.

## PC remote control (9777)
The updated local_runner.workflow.yml is a ready-to-install workflow template.
Copy it into .github/workflows/naver-land-local.yml on the default branch of
a dedicated private repo with the naver-land source directory, and register
an interactive Windows runner with the custom label naver-land.
It supports probe, chrome_start, inspect, collect, status, export, selftest.
No Python reinstall or pip installation: remote_dispatch.ps1 uses python.exe
from the runner user PATH. A local configuration must be verified before
collect, with optional exact region/type/trade filtering. Data stays local;
status logs counts. Cancel a running job through Actions UI; restart reuses
the existing local checkpoint. Current actual site selectors are not verified.

## Live client log
Every collection action and saved response appends to
%USERPROFILE%\HITEL-NaverLand\live.log and live_events.jsonl.
The original Ajax payloads remain in ajax.jsonl, and SQLite retains deduplicated
counts. A new PowerShell window can watch the log without interrupting collection:
```powershell
Get-Content "$env:USERPROFILE\HITEL-NaverLand\live.log" -Encoding UTF8 -Tail 40 -Wait
```
Or run Watch_Live.ps1 from this directory. Ctrl+C stops only the viewer.
