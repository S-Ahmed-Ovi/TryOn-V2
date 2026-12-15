# TryOn one-click setup for Windows (called by setup.bat). Re-runnable: every step checks what is already there.
param(
    [switch]$NoDocker,
    [string]$Container = "tryon-db",
    [int]$Port = 5433
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
function Step($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function Fail($t) { Write-Host ""; Write-Host $t -ForegroundColor Red; exit 1 }
function NewSecret($n) { -join ((48..57) + (65..90) + (97..122) | Get-Random -Count $n | ForEach-Object { [char]$_ }) }
function SetEnvLine($file, $key, $value) {
    $lines = @()
    if (Test-Path $file) { $lines = Get-Content $file }
    $found = $false
    $lines = $lines | ForEach-Object { if ($_ -match "^\s*$key=") { $found = $true; "$key=$value" } else { $_ } }
    if (-not $found) { $lines += "$key=$value" }
    [IO.File]::WriteAllLines((Join-Path $Root $file), [string[]]$lines)
}
function EnvValue($file, $key) {
    if (-not (Test-Path $file)) { return "" }
    $l = Get-Content $file | Where-Object { $_ -match "^\s*$key=" } | Select-Object -Last 1
    if ($l) { return ($l -replace "^\s*$key=", "").Trim() } else { return "" }
}

# 1. Python ------------------------------------------------------------------------------------
Step "Python"
$py = $null
foreach ($v in "3.12", "3.11", "3.13", "3.10") {
    try { & py "-$v" -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @("py", "-$v"); break } } catch {}
}
if (-not $py) {
    try { & python -c "import sys; sys.exit(0 if (3,10)<=sys.version_info[:2]<(3,14) else 1)" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @("python") } } catch {}
}
if (-not $py) { Fail "Python 3.10 - 3.13 was not found. Install Python 3.12 from https://www.python.org/downloads/ (tick 'Add python.exe to PATH') and run setup.bat again." }
Write-Host "Using $($py -join ' ')"
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    $pyExe = $py[0]; $pyArgs = @($py | Select-Object -Skip 1)
    & $pyExe @pyArgs -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create .venv." }
}
Step "Installing packages (the first time takes a few minutes)"
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -e . --quiet
if ($LASTEXITCODE -ne 0) { Fail "Package installation failed. If the message mentions 'Microsoft Visual C++', install https://aka.ms/vs/17/release/vc_redist.x64.exe and run setup.bat again." }

# 2. .env ----------------------------------------------------------------------------------------
Step "Settings (.env)"
if (-not (Test-Path ".env")) {
    $example = @("env.example", ".env.example") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $example) { Fail "env.example is missing from this folder." }
    Copy-Item $example ".env"
    Write-Host "Created .env from $example"
}
$secret = EnvValue ".env" "TRYON_SECRET_KEY"
if (-not $secret -or $secret -like "change-me*") {
    SetEnvLine ".env" "TRYON_SECRET_KEY" (NewSecret 48)
    Write-Host "Made a new secret key."
}

# 3. database ------------------------------------------------------------------------------------
Step "Database"
$dbUrl = EnvValue ".env" "TRYON_DATABASE_URL"
$placeholder = (-not $dbUrl) -or ($dbUrl -like "*YOUR_PASSWORD*")
if (-not $NoDocker -and $placeholder) {
    $docker = Get-Command docker -ErrorAction SilentlyContinue
    if (-not $docker) { Fail "Docker was not found. Install Docker Desktop, or set TRYON_DATABASE_URL in .env and run: setup.bat -NoDocker" }
    & docker info *> $null
    if ($LASTEXITCODE -ne 0) { Fail "Docker Desktop is not running. Start it, wait until it says 'running', then run setup.bat again." }
    $exists = (& docker ps -a --filter "name=^/$Container$" --format "{{.Names}}")
    if ($exists) {
        Write-Host "Using the existing container $Container"
        & docker start $Container | Out-Null
        $envs = & docker inspect $Container --format "{{range .Config.Env}}{{println .}}{{end}}"
        $pw = ($envs | Where-Object { $_ -like "POSTGRES_PASSWORD=*" }) -replace "POSTGRES_PASSWORD=", ""
        $user = ($envs | Where-Object { $_ -like "POSTGRES_USER=*" }) -replace "POSTGRES_USER=", ""; if (-not $user) { $user = "postgres" }
        $db = ($envs | Where-Object { $_ -like "POSTGRES_DB=*" }) -replace "POSTGRES_DB=", ""; if (-not $db) { $db = "tryon_db" }
        $hostPort = (& docker port $Container 5432) | Select-Object -First 1
        if (-not $hostPort) { Fail "The container $Container does not publish port 5432. Recreate it or use another name: setup.bat -Container tryon-db2" }
        $Port = [int]($hostPort -split ":")[-1]
    } else {
        $user = "postgres"; $db = "tryon_db"; $pw = NewSecret 24
        Write-Host "Creating the container $Container (PostgreSQL 16, port $Port)"
        & docker run -d --name $Container -e POSTGRES_USER=$user -e POSTGRES_PASSWORD=$pw -e POSTGRES_DB=$db -p "${Port}:5432" `
            -v "${Container}-data:/var/lib/postgresql/data" --restart unless-stopped postgres:16 | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail "Could not create the container. Is port $Port free? Try: setup.bat -Port 5435" }
    }
    Write-Host "Waiting for PostgreSQL..."
    $ok = $false
    for ($i = 0; $i -lt 60; $i++) { & docker exec $Container pg_isready -U $user *> $null; if ($LASTEXITCODE -eq 0) { $ok = $true; break }; Start-Sleep 2 }
    if (-not $ok) { Fail "PostgreSQL in $Container did not start. See: docker logs $Container" }
    SetEnvLine ".env" "TRYON_DATABASE_URL" "postgresql+psycopg://${user}:${pw}@localhost:${Port}/${db}"
    Set-Content ".tryon-docker" $Container -NoNewline
    Write-Host "TRYON_DATABASE_URL set in .env (container $Container, port $Port)."
} elseif ($placeholder) {
    Fail "Set TRYON_DATABASE_URL in .env (your PostgreSQL user, password, port and database), then run setup.bat -NoDocker again."
} else {
    Write-Host "Using TRYON_DATABASE_URL from .env"
}
& $venvPy scripts\create_database.py
if ($LASTEXITCODE -ne 0) { Fail "Could not create or reach the database. Check TRYON_DATABASE_URL in .env." }

Step "Tables (migrations)"
& $venvPy -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { Fail "The migration failed. Read the message above." }

# 4. first platform administrator ------------------------------------------------------------------
Step "Platform administrator"
$admins = & $venvPy -c "import sys; sys.path.insert(0, 'src'); from sqlalchemy import select; from tryon.config import load_settings; from tryon.saas.db import Database; from tryon.saas.models import User; db = Database(load_settings().database_url); s = db.system().__enter__(); print(','.join(u.email for u in s.scalars(select(User).where(User.is_platform_admin.is_(True)))))"
if ($admins) {
    Write-Host "Platform administrator(s): $admins"
    Write-Host "Forgot the password? reset_password.bat $(($admins -split ',')[0])"
} else {
    $email = "admin@tryon.local"
    $pw = (NewSecret 6) + "-" + (NewSecret 6) + "-" + (NewSecret 6)
    & $venvPy scripts\create_admin.py --email $email --password $pw
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the administrator." }
    $url = EnvValue ".env" "TRYON_PUBLIC_URL"; if (-not $url) { $url = "http://localhost:8000" }
    @("TryOn - first sign-in (delete this file after you have changed the password)", "",
      "Sign in at:       $url/app   (the same page for everyone; you land in the admin console)", "", "Email:     $email", "Password:  $pw", "",
      "Locked out later? Run: reset_password.bat $email") | Set-Content "FIRST-LOGIN.txt"
    Write-Host "Created $email - the password is in FIRST-LOGIN.txt" -ForegroundColor Green
}

Step "Check"
& $venvPy -m tryon doctor
Write-Host ""
Write-Host "Done. Start TryOn with start.bat" -ForegroundColor Green
exit 0
