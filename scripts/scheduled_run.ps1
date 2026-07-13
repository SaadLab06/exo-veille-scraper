# scheduled_run.ps1 — Veille Exo automated run
# Triggers `python -m src.main run-all` end-to-end (discover + enrich v2 + sync).
# Output logs to data/runs/scheduled-<timestamp>.log.
# Intended to be invoked from Windows Task Scheduler.

$ErrorActionPreference = "Continue"
$ProjectRoot = "E:\Saad\actors"

# Move into the project root
Set-Location -Path $ProjectRoot

# Load .env (.env is dotenv-style — pydantic-settings will pick this up)
if (-not (Test-Path ".env")) {
    Write-Error "Missing $ProjectRoot\.env"
    exit 1
}

# Optional runtime overrides — adjust here if you want different budget/iterations
$env:MAX_COST_USD = "5.0"
$env:MAX_ITERATIONS = "4"
$env:LOG_LEVEL = "INFO"

# Build a timestamped log path
$Timestamp = Get-Date -Format "yyyy-MM-dd_HH-mm-ss"
$LogDir = "$ProjectRoot\data\runs"
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }
$LogFile = "$LogDir\scheduled-$Timestamp.log"

Write-Host "[$(Get-Date -Format 'HH:mm:ss')] Starting Veille Exo run-all"
Write-Host "Log file: $LogFile"

# Run the pipeline — output captured to log
python -m src.main run-all 2>&1 | Tee-Object -FilePath $LogFile

$ExitCode = $LASTEXITCODE
Write-Host "[$(Get-Date -Format 'HH:mm:ss')] Run complete (exit code $ExitCode)"

# Read summary from latest snapshot for a one-line status
if (Test-Path "$ProjectRoot\data\runs\latest.json") {
    $snapshot = Get-Content "$ProjectRoot\data\runs\latest.json" -Raw | ConvertFrom-Json
    Write-Host ("[summary] run_id={0} cost=`${1:N4} confirmed={2} unconfirmed={3} airtable={4} errors={5}" -f `
        $snapshot.run_id, $snapshot.total_cost_usd, $snapshot.total_actors_confirmed, `
        $snapshot.total_actors_unconfirmed, $snapshot.airtable_upserted, $snapshot.errors.Count)
}

exit $ExitCode
