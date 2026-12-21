$ErrorActionPreference='Stop'
$root=$PSScriptRoot
$port=8000
$hostAddress=if($env:FIN_AGENT_HOST){$env:FIN_AGENT_HOST}else{'127.0.0.1'}
$listener=Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if($listener){
  Write-Output ('ALREADY_RUNNING=http://localhost:'+ $port +' PID='+$listener.OwningProcess)
  exit 0
}
$py=if($env:FIN_AGENT_PYTHON){$env:FIN_AGENT_PYTHON}else{(Get-Command python -ErrorAction Stop).Source}
$stamp=Get-Date -Format 'yyyyMMdd-HHmmss'
$log=Join-Path $root ('server-'+$stamp+'.log')
$err=Join-Path $root ('server-'+$stamp+'.err')
$p=Start-Process -FilePath $py -ArgumentList @('-u','-m','uvicorn','api.main:app','--app-dir','backend','--host',"$hostAddress",'--port',"$port") -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError $err -PassThru
Write-Output ('STARTED=http://localhost:'+ $port +' PID='+$p.Id)
Write-Output ('LOG='+$log)
Write-Output ('ERROR_LOG='+$err)
