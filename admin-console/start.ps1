$ErrorActionPreference = 'Stop'
$adminRoot = $PSScriptRoot
$adminPython = Join-Path (Split-Path $adminRoot) '.admin-venv/Scripts/python.exe'
if (!(Test-Path (Join-Path $adminRoot '.local.json'))) { throw 'Create .local.json as described in README.md first.' }
Set-Location $adminRoot
& $adminPython migrate.py check
if ($LASTEXITCODE -ne 0) { throw 'Database schema is not ready. Stop the administration, run migrate.py upgrade, then start it again. See README.md.' }
& $adminPython -m uvicorn app:app --host 127.0.0.1 --port 8090
