@echo off
setlocal
cd /d "<WORKSPACE>\agentworkplace3\event-tracker"
netstat -ano | findstr 8770 | findstr LISTENING >nul
if errorlevel 1 (
  start "Event Tracker" /min "C:\py\python.exe" "server\app.py"
)
powershell -NoProfile -Command "for($i=0;$i -lt 30;$i++){ try { $r=Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8770/api/health' -TimeoutSec 1; if($r.StatusCode -eq 200){ exit 0 } } catch {}; Start-Sleep -Milliseconds 500 }"
start "" "http://127.0.0.1:8770"
endlocal
