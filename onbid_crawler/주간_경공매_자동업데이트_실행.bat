@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo ======================================================================
echo   [Dooin Auction] Weekly Auto Crawl + KakaoGeocode + DB/AWS Deploy
echo ======================================================================
python -u weekly_auto_pipeline.py %*
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Pipeline exited with code %ERRORLEVEL%
    exit /b %ERRORLEVEL%
)
echo [DONE] Weekly pipeline completed successfully.
