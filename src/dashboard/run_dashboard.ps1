# Start the React Sentiment Dashboard
# Requires: pip install websockets
#
# Production:  python src/dashboard/realtime_server.py
#              -> Open http://localhost:8008
#
# Development: cd src/dashboard/frontend; npm run dev
#              -> Open http://localhost:5173

Write-Host "Installing websockets library..." -ForegroundColor Cyan
pip install websockets -q 2>$null

Write-Host ""
Write-Host "╔══════════════════════════════════════════════╗" -ForegroundColor Cyan
Write-Host "║  Real-Time Sentiment Dashboard               ║" -ForegroundColor Cyan
Write-Host "╠══════════════════════════════════════════════╣" -ForegroundColor Cyan
Write-Host "║  Dashboard : http://localhost:8008           ║" -ForegroundColor Cyan
Write-Host "║  WebSocket : ws://localhost:8008             ║" -ForegroundColor Cyan
Write-Host "║  REST API  : http://localhost:8008/api/health║" -ForegroundColor Cyan
Write-Host "╚══════════════════════════════════════════════╝" -ForegroundColor Cyan
Write-Host ""

$env:ES_URL = "http://localhost:9200"
python src/dashboard/realtime_server.py
