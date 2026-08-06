<#
    One-time setup for KnowledgeHub AI on a fresh Windows machine.

    Run from the repo root:

        powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

    Assumes Python 3.12, Node, and PostgreSQL 18 (with the pgvector
    extension already created in the target database) are installed —
    see README.md for those steps.
#>

$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $repo "backend"
$frontend = Join-Path $repo "frontend"
$venv = Join-Path $backend ".venv"
$venvPython = Join-Path $venv "Scripts\python.exe"

function Step($message) {
    Write-Host ""
    Write-Host "==> $message" -ForegroundColor Cyan
}

function Fail($message) {
    Write-Host ""
    Write-Host "SETUP FAILED: $message" -ForegroundColor Red
    exit 1
}

# ---------------------------------------------------------------- Python 3.12

Step "Checking Python"

# Not a style preference: torch publishes no wheels for 3.13/3.14, and the
# stray cpython-314 .pyc files in this repo are what that failure looks like.
# The bare `python` on PATH is often Anaconda's, so ask the py launcher for
# 3.12 by version before falling back to it.
$python = $null

if (Get-Command py -ErrorAction SilentlyContinue) {
    $candidate = & py -3.12 -c "import sys; print(sys.executable)" 2>$null
    if ($LASTEXITCODE -eq 0 -and $candidate) { $python = $candidate.Trim() }
}

if (-not $python) {
    $onPath = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $onPath) { Fail "no Python found. Install Python 3.12 and tick 'Add python.exe to PATH'." }

    $onPathVersion = & $onPath -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ($onPathVersion -ne "3.12") {
        Fail "Python 3.12 is required, found $onPathVersion at $onPath. torch has no wheels for $onPathVersion. Install 3.12: winget install Python.Python.3.12"
    }
    $python = $onPath
}

$version = & $python -c "import sys; print('%d.%d' % sys.version_info[:2])"
Write-Host "    found Python $version at $python"

if ($version -ne "3.12") {
    Fail "Python 3.12 is required, found $version. torch has no wheels for $version."
}

# --------------------------------------------------------------- Virtual env

Step "Creating the virtual environment"

if (Test-Path $venvPython) {
    Write-Host "    backend\.venv already exists, reusing it"
} else {
    & $python -m venv $venv
    if (-not (Test-Path $venvPython)) { Fail "venv creation did not produce $venvPython" }
    Write-Host "    created backend\.venv"
}

& $venvPython -m pip install --upgrade pip --quiet
if ($LASTEXITCODE -ne 0) { Fail "pip self-upgrade failed" }

# ------------------------------------------------------------------- Packages

Step "Installing torch (CPU build, ~200 MB)"

# Must precede requirements.txt: sentence-transformers depends on torch, so
# installing that file first would resolve the 2-3 GB CUDA build from PyPI.
& $venvPython -m pip install torch==2.13.0 --index-url https://download.pytorch.org/whl/cpu
if ($LASTEXITCODE -ne 0) { Fail "torch install failed" }

Step "Installing the remaining Python packages"

& $venvPython -m pip install -r (Join-Path $backend "requirements.txt")
if ($LASTEXITCODE -ne 0) { Fail "pip install -r backend\requirements.txt failed" }

# ----------------------------------------------------------------------- .env

Step "Checking backend\.env"

$envFile = Join-Path $backend ".env"
$envExample = Join-Path $backend ".env.example"

if (Test-Path $envFile) {
    Write-Host "    backend\.env already exists, leaving it alone"
} else {
    Copy-Item $envExample $envFile
    Write-Host ""
    Write-Host "    Created backend\.env from the template." -ForegroundColor Yellow
    Write-Host "    Open it and fill in these two values, then re-run this script:" -ForegroundColor Yellow
    Write-Host "      DATABASE_URL    postgresql://postgres:<password>@localhost:5432/knowledgehub"
    Write-Host "      GEMINI_API_KEY  your key from https://aistudio.google.com/apikey"
    exit 1
}

$envText = Get-Content $envFile -Raw
if ($envText -match "your-gemini-api-key" -or $envText -match "user:password") {
    Fail "backend\.env still contains template placeholders. Fill in DATABASE_URL and GEMINI_API_KEY."
}

# ------------------------------------------------------------------- Frontend

Step "Building the frontend"

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { Fail "npm is not on PATH. Install Node.js 24." }

Push-Location $frontend
try {
    & npm ci
    if ($LASTEXITCODE -ne 0) { Fail "npm ci failed" }

    & npm run build
    if ($LASTEXITCODE -ne 0) { Fail "npm run build failed" }
} finally {
    Pop-Location
}

if (-not (Test-Path (Join-Path $frontend "dist\index.html"))) {
    Fail "the build produced no frontend\dist\index.html"
}

# ----------------------------------------------------------------- Migrations

Step "Applying database migrations"

# CWD must be backend\ — alembic.ini, .env, and uploads\ are all relative.
Push-Location $backend
try {
    & $venvPython -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) {
        Fail "alembic upgrade head failed. Check DATABASE_URL, that Postgres is running, and that 'CREATE EXTENSION vector;' was run inside the knowledgehub database."
    }
} finally {
    Pop-Location
}

Write-Host ""
Write-Host "Setup complete." -ForegroundColor Green
Write-Host "Start the app with:  scripts\start.bat   (or scripts\start.ps1)"
Write-Host "Then open:           http://localhost:8000"
