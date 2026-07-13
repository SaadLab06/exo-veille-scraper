# install_scheduled_task.ps1 — One-time installer for the Veille Exo Windows scheduled task.
# Run as Administrator. Creates "VeilleExo-RunAll" that triggers daily at 03:00 (Europe/Paris time on this PC).
#
# Usage (in an elevated PowerShell):
#   cd E:\Saad\actors
#   .\scripts\install_scheduled_task.ps1
#
# To remove later: Unregister-ScheduledTask -TaskName "VeilleExo-RunAll" -Confirm:$false

$TaskName = "VeilleExo-RunAll"
$ScriptPath = "E:\Saad\actors\scripts\scheduled_run.ps1"

# Verify script exists
if (-not (Test-Path $ScriptPath)) {
    Write-Error "Cannot find $ScriptPath"
    exit 1
}

# Build the action — run PowerShell with the scheduled_run.ps1 script
$Action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`"" `
    -WorkingDirectory "E:\Saad\actors"

# Trigger: daily at 3 AM. Adjust as needed.
$Trigger = New-ScheduledTaskTrigger -Daily -At "03:00"

# Settings: don't run on battery, allow start if PC was off, etc.
$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -DontStopOnIdleEnd `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2)

# Principal: run as current user, only when logged on (safer than SYSTEM)
$Principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Highest

# Register (or replace existing)
$Existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($Existing) {
    Write-Host "Replacing existing task '$TaskName'..."
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Principal $Principal `
    -Description "Veille Exo — daily discovery + enrichment + Airtable sync at 03:00."

Write-Host ""
Write-Host "Installed scheduled task: $TaskName"
Write-Host "  Trigger: Daily 03:00"
Write-Host "  Action:  powershell -File $ScriptPath"
Write-Host "  Logs:    E:\Saad\actors\data\runs\scheduled-*.log"
Write-Host ""
Write-Host "Run now (test): Start-ScheduledTask -TaskName `"$TaskName`""
Write-Host "View runs:      Get-ScheduledTaskInfo -TaskName `"$TaskName`""
Write-Host "Remove:         Unregister-ScheduledTask -TaskName `"$TaskName`" -Confirm:`$false"
