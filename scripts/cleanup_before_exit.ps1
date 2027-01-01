# Antigravity / VS Code 종료 전 안전 정리 스크립트
# 보존 대상: data/, backend/data/, harness/baselines/, tests/mock/, scratch/dev_restriction_shp/, scratch/gris_shp/, 실행 중 대화 DB
$ErrorActionPreference = 'SilentlyContinue'
$proj = "C:\Users\llll\Documents\두인경매\바이브코딩"
$freedBytes = 0

function Remove-SafePath($targetPath) {
    if (-not (Test-Path $targetPath)) { return }
    # 안전 가드: 절대 보존 경로 차단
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

# 1. 프로젝트 대용량 로그 비우기 (0B 초기화)
foreach ($logFile in @("$proj\backend\server.log", "$proj\server.log")) {
    if (Test-Path $logFile) {
        $len = (Get-Item $logFile).Length
        if ($len -gt 0) {
            Clear-Content -Path $logFile
            $freedBytes += $len
        }
    }
}

# 2. 프로젝트 __pycache__ 정리 (harness/baselines, tests/mock 제외)
Get-ChildItem -Path $proj -Directory -Recurse -Filter "__pycache__" -Force | Where-Object {
    $_.FullName -notmatch 'harness\\baselines|tests\\mock'
} | ForEach-Object { Remove-SafePath $_.FullName }

# 3. scratch/ 임시파일 및 미사용 venv 정리 (SHP 원본 폴더 2종 보존)
$scratchDir = "$proj\scratch"
if (Test-Path $scratchDir) {
    Get-ChildItem -Path $scratchDir -Force | Where-Object {
        $_.Name -notin @("dev_restriction_shp", "gris_shp")
    } | ForEach-Object { Remove-SafePath $_.FullName }
}

# 4. VS Code / Antigravity 크래시 덤프 & 오래된 로그 정리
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

# 5. Antigravity 오래된 시스템 로그 정리 (최근 1시간 이내 실행 중 로그 제외)
$agyLog = "C:\Users\llll\.gemini\antigravity\log"
if (Test-Path $agyLog) {
    Get-ChildItem -Path $agyLog -File -Force | Where-Object {
        $_.LastWriteTime -lt (Get-Date).AddHours(-1)
    } | ForEach-Object { Remove-SafePath $_.FullName }
}

$freedMB = [math]::Round($freedBytes / 1MB, 2)
Write-Host "CLEANUP_DONE freed_mb=$freedMB"
