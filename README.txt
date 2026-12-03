HITEL Naver Land PC remote control - CDP 9777
Source commit b24b34027b5ebfa63be26859ab708d0aa76b98e8

1. Extract the ZIP into a directory.
2. Existing Python and Playwright are used. No automatic installation.
3. If Chrome is already running on 9777, do not restart it.
4. Local probe:
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\naver-land\remote_dispatch.ps1" -Mode probe
5. Local inspection:
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\naver-land\remote_dispatch.ps1" -Mode inspect
6. To operate via GitHub Actions, copy the included .github and naver-land
   directories into the default branch of a dedicated PRIVATE repository.
   Register an interactive Windows self-hosted runner with label naver-land.
   Use Actions > Naver Land - PC remote control (9777) > Run workflow.
   Choose probe first. Collection requires verified local config.json.
7. Data stays under %USERPROFILE%\HITEL-NaverLand. No raw data uploaded.
   Available modes: probe, chrome_start, inspect, collect, status, export, selftest.

Scope: Python logic tests passed; real site selectors and GitHub Runner
connection still require live verification. No automatic scheduled execution.
