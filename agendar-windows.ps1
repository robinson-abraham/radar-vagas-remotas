param(
    [ValidatePattern('^(?:[01]\d|2[0-3]):[0-5]\d$')]
    [string]$Horario = '08:00'
)

$ErrorActionPreference = 'Stop'
$raiz = $PSScriptRoot
$configuracao = Join-Path $raiz '.env'
if (-not (Test-Path -LiteralPath $configuracao)) {
    throw 'Crie o .env e configure o webhook antes de agendar.'
}

$console = (& python -c 'import sys; print(sys.executable)').Trim()
if ($LASTEXITCODE -ne 0) { throw 'Não foi possível identificar o Python.' }
$pythonSemJanela = Join-Path (Split-Path -Parent $console) 'pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonSemJanela)) { throw 'pythonw.exe não encontrado.' }

$programa = Join-Path $raiz 'radar.py'
$arquivoLog = Join-Path $raiz 'data\radar.log'
$argumentos = '"{0}" --log-file "{1}"' -f $programa, $arquivoLog
$acao = New-ScheduledTaskAction -Execute $pythonSemJanela -Argument $argumentos -WorkingDirectory $raiz
$gatilho = New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.Add([timespan]::Parse($Horario)))
$usuario = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $usuario -LogonType Interactive -RunLevel Limited
$ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew
$tarefa = 'Radar de Vagas Remotas'
Register-ScheduledTask -TaskName $tarefa -Description 'Envia vagas de TI ao Discord' `
    -Action $acao -Trigger $gatilho -Principal $principal -Settings $ajustes -Force | Out-Null
Get-ScheduledTaskInfo -TaskName $tarefa | Select-Object TaskName, NextRunTime
