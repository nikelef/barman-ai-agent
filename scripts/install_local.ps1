$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$pythonw = Join-Path $projectRoot '.venv\Scripts\pythonw.exe'
$supervisor = Join-Path $projectRoot 'scripts\supervise.py'
if (-not (Test-Path -LiteralPath $pythonw)) { throw 'Install the project virtual environment first.' }
$stopFile = Join-Path $projectRoot 'data\service.stop'
if (Test-Path -LiteralPath $stopFile) { Remove-Item -LiteralPath $stopFile -Force }
$taskName = 'BARMAN AI Bartender'
$action = New-ScheduledTaskAction -Execute $pythonw -Argument ('"' + $supervisor + '"') -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Description 'BARMAN free virtual-beer agent with persistent state and automatic recovery.' -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
Write-Output 'BARMAN task installed and started.'

