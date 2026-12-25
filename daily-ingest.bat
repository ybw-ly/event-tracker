@echo off
rem Event Tracker daily due-source ingest (schtasks wrapper).
rem Created 2026-11-26 by agent; registered as scheduled task EventTracker-DailyIngest.
cd /d "<WORKSPACE>\agentworkplace3\event-tracker"
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
"C:\py\python.exe" scripts\ingest_once.py >> data\daily_ingest.log 2>&1
