$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$dataRoot = Join-Path $projectRoot 'data'
New-Item -ItemType Directory -Force -Path $dataRoot | Out-Null
Set-Content -LiteralPath (Join-Path $dataRoot 'service.stop') -Value 'Cloud scheduling is active; local service disabled.'

$task = Get-ScheduledTask -TaskName 'BARMAN AI Bartender' -ErrorAction SilentlyContinue
if ($task) {
    Disable-ScheduledTask -InputObject $task | Out-Null
}

# Allow the old scheduler's bounded sleep to end before stopping owned processes.
$deadline = (Get-Date).AddSeconds(65)
do {
    $owned = @()
    foreach ($pidFile in @('app.pid', 'supervisor.pid')) {
        $pidPath = Join-Path $dataRoot $pidFile
        if (-not (Test-Path -LiteralPath $pidPath)) { continue }
        $processNumber = 0
        if (-not [int]::TryParse((Get-Content -LiteralPath $pidPath -Raw).Trim(), [ref]$processNumber)) { continue }
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$processNumber"
        if ($process -and $process.CommandLine -like "*$projectRoot*" -and
            $process.CommandLine -match 'scripts[\\/](supervise|run_local)\.py') {
            $owned += $process
        }
    }
    if ($owned.Count -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 2 }
} while ($owned.Count -and (Get-Date) -lt $deadline)

foreach ($process in $owned) {
    Stop-Process -Id $process.ProcessId -ErrorAction SilentlyContinue
}
if ($task) { Stop-ScheduledTask -InputObject $task -ErrorAction SilentlyContinue }
Write-Output 'Local BARMAN task disabled. Cloud scheduling requires no PC process.'
