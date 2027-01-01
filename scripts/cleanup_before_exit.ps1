# Safe pre-exit cleanup script for Antigravity / VS Code (ASCII-safe for PowerShell 5.1)
# Preserves: data/, backend/data/, harness/baselines/, tests/mock/, scratch/dev_restriction_shp/, scratch/gris_shp/
$ErrorActionPreference = 'SilentlyContinue'
$proj = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$freedBytes = 0

function Remove-SafePath($targetPath) {
    if (-not (Test-Path $targetPath)) { return }
    if ($targetPath -match 'harness\\baselines|tests\\mock|backend\\data|dev_restriction_shp|gris_shp') { return }
    $size = 0
    if (Test-Path $targetPath -PathType Container) {
        $size = (Get-ChildItem -Path $targetPath -Recurse -File -Force | Measure-Object -Property Length -Sum).Sum
        Remove-Item -Path $targetPath -Recurse -Force
    } else {
        $size = (Get-Item -Path $targetPath -Force).Length
        Remove-Item -Path $targetPath -Force
    }
    if ($size) { $script:freedBytes += $size }
}

# 1. Truncate large server logs
foreach ($logFile in @((Join-Path $proj "backend\server.log"), (Join-Path $proj "server.log"))) {
    if (Test-Path $logFile) {
        $len = (Get-Item $logFile).Length
        if ($len -gt 0) {
            Clear-Content -Path $logFile
            $freedBytes += $len
        }
    }
}

# 2. Clean __pycache__ directories (excluding protected baseline/mock dirs)
Get-ChildItem -Path $proj -Directory -Recurse -Filter "__pycache__" -Force | Where-Object {
    $_.FullName -notmatch 'harness\\baselines|tests\\mock'
} | ForEach-Object { Remove-SafePath $_.FullName }

# 3. Clean temporary scratch files while preserving SHP folders
$scratchDir = Join-Path $proj "scratch"
if (Test-Path $scratchDir) {
    Get-ChildItem -Path $scratchDir -Force | Where-Object {
        $_.Name -notin @("dev_restriction_shp", "gris_shp")
    } | ForEach-Object { Remove-SafePath $_.FullName }
}

# 4. Clean IDE Crashpad dumps and old logs (> 1 hour old)
$appdata = $env:APPDATA
if ($appdata) {
    foreach ($sub in @("Code\Crashpad\reports", "Code\logs", "Antigravity\logs")) {
        $p = Join-Path $appdata $sub
        if (Test-Path $p) {
            Get-ChildItem -Path $p -Force | Where-Object {
                $_.LastWriteTime -lt (Get-Date).AddHours(-1)
            } | ForEach-Object { Remove-SafePath $_.FullName }
        }
    }
}

# 5. Clean old Antigravity system logs (> 1 hour old)
$agyLog = Join-Path $env:USERPROFILE ".gemini\antigravity\log"
if (Test-Path $agyLog) {
    Get-ChildItem -Path $agyLog -File -Force | Where-Object {
        $_.LastWriteTime -lt (Get-Date).AddHours(-1)
    } | ForEach-Object { Remove-SafePath $_.FullName }
}

$freedMB = [math]::Round($freedBytes / 1MB, 2)
Write-Host "CLEANUP_DONE freed_mb=$freedMB"
