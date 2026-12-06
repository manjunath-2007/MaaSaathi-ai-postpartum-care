# MaaSaathi Phone Stopper
# Stops uvicorn listening on port 8000 and any active cloudflared tunnel processes.

Write-Host "Stopping MaaSaathi phone runner processes..." -ForegroundColor Cyan

# 1. Stop any process listening on port 8000 (Uvicorn)
$connections = Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue
if ($connections) {
    foreach ($conn in $connections) {
        $pId = $conn.OwningProcess
        if ($pId -gt 0) {
            $p = Get-Process -Id $pId -ErrorAction SilentlyContinue
            if ($p) {
                Write-Host "Stopping backend process: $($p.ProcessName) (PID: $pId)" -ForegroundColor Yellow
                Stop-Process -Id $pId -Force -ErrorAction SilentlyContinue
            }
        }
    }
} else {
    Write-Host "No process found listening on port 8000." -ForegroundColor Gray
}

# 2. Stop cloudflared processes
$cloudflaredProcs = Get-Process -Name cloudflared -ErrorAction SilentlyContinue
if ($cloudflaredProcs) {
    foreach ($cp in $cloudflaredProcs) {
        Write-Host "Stopping Cloudflare tunnel process (PID: $($cp.Id))" -ForegroundColor Yellow
        Stop-Process -Id $cp.Id -Force -ErrorAction SilentlyContinue
    }
} else {
    Write-Host "No cloudflared process running." -ForegroundColor Gray
}

Write-Host "`nAll phone runner services stopped." -ForegroundColor Green
