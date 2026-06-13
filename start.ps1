# Jalankan backend + frontend News Scraper
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "Starting Backend API on http://localhost:8001 ..."
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$root\backend'; `$env:PYTHONIOENCODING='utf-8'; ..\backend\venv\Scripts\python main.py"
)

Start-Sleep -Seconds 2

Write-Host "Starting Frontend on http://localhost:3000 ..."
Start-Process powershell -ArgumentList @(
    "-NoExit", "-Command",
    "cd '$root\frontend'; npm run dev"
)

Write-Host ""
Write-Host "Buka: http://localhost:3000/news-search"
Write-Host "API : http://localhost:8001"
