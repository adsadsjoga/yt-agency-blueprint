@echo off
setlocal
set "ROOT=%~dp0.."
for %%I in ("%ROOT%") do set "ROOT=%%~fI"
powershell -NoProfile -Command "$root='%ROOT%'; $cfg=Join-Path $root 'channel.json'; $port=8212; if(Test-Path $cfg){ try{ $p=(Get-Content $cfg -Raw | ConvertFrom-Json).ports.renderQueue; if($p){$port=[int]$p} }catch{} }; if(-not (Test-NetConnection -ComputerName 127.0.0.1 -Port $port -InformationLevel Quiet -WarningAction SilentlyContinue)){ Start-Process -FilePath 'pythonw' -ArgumentList (Join-Path $root 'tools\fila_render.py') -WorkingDirectory $root -WindowStyle Hidden; Start-Sleep -Seconds 1 }; Start-Process ('http://127.0.0.1:' + $port)"
