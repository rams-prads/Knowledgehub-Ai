<#
    Start KnowledgeHub AI. One process, one port.

        powershell -ExecutionPolicy Bypass -File scripts\start.ps1

    Then open http://localhost:8000 — FastAPI serves both the API and the
    built React app, so there is no second server and no proxy.

    Startup takes 10-20 s while the embedding model loads. The app is ready
    when uvicorn prints "Application startup complete."
    Stop it with Ctrl+C.
#>

$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $repo "backend"
$venvPython = Join-Path $backend ".venv\Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    Write-Host "No virtual environment found at backend\.venv." -ForegroundColor Red
    Write-Host "Run scripts\setup.ps1 first."
    exit 1
}

if (-not (Test-Path (Join-Path $repo "frontend\dist\index.html"))) {
    Write-Host "frontend\dist is missing — the API would start but no UI would be served." -ForegroundColor Red
    Write-Host "Run: cd frontend; npm run build"
    exit 1
}

# Everything below is CWD-relative: .env, uploads\, and alembic.ini.
Set-Location $backend

& $venvPython -m alembic upgrade head
if ($LASTEXITCODE -ne 0) {
    Write-Host "alembic upgrade head failed — is PostgreSQL running?" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Starting KnowledgeHub AI on http://localhost:8000" -ForegroundColor Cyan
Write-Host "(first start downloads ~130 MB of model weights; later starts take ~15 s)"
Write-Host ""

# --host 127.0.0.1 keeps this loopback-only. The app has no authentication,
# so do not widen it to 0.0.0.0 without adding some.
#
# No --reload: a restart kills in-flight ingestion BackgroundTasks, which the
# lifespan sweep then marks "failed". No --workers: each worker loads its own
# copy of the model and cannot see the others' background jobs.
& $venvPython -m uvicorn main:app --host 127.0.0.1 --port 8000
