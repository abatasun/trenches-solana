@echo off
REM [K188 27/11] Regime Engine v2 - INSTANCE SOLANA (paper) - clone terpisah
REM Isolasi total dari engine RH: direktori D:\bots\trenches-solana (clone penuh).
REM Semua journal/state/log/dashboard lahir di dalam clone - RH tak tersentuh.
REM Entry = regime_live_sol (bukan regime_live) supaya watchdog RH tidak menghitung
REM proses Solana sbg "engine RH hidup" (K54b guard - cek CommandLine match).
REM
REM [K188c] Guard single-instance TIDAK di bat ini: regime_live_sol.py memegang
REM lock OS di logs\regime_sol.lock (auto-lepas saat proses mati). Start kedua
REM langsung keluar dengan pesan "instance lain sudah jalan".
chcp 65001 >nul
title Regime Engine SOLANA (paper)
cd /d D:\bots\trenches-solana

set TRENCHES_NETWORK=solana
rem [K189 27/11] kuota Gecko: 6s/call per proses (10 req/menit) + stagger 20 menit
if not defined GECKO_MIN_GAP_S set GECKO_MIN_GAP_S=6
if not defined REGIME_CYCLE_OFFSET_MIN set REGIME_CYCLE_OFFSET_MIN=20
if not defined RISK_MAX_OPEN set RISK_MAX_OPEN=30

:loop
echo [Regime-SOL] Engine v2 starting (24/7) - network=solana
echo [Regime-SOL] Mode: PAPER (safety lock - tidak ada order nyata)
echo.
"..\eth-usdc-base-bot\.venv\Scripts\python.exe" -X utf8 -u -m regime_live_sol
echo [Regime-SOL] Runner berhenti. (exit code %ERRORLEVEL%)
if "%ERRORLEVEL%"=="3" (
  echo [Regime-SOL] Instance lain sudah jalan - bat ini keluar, tidak loop.
  exit /b 0
)
timeout /t 15 /nobreak >nul
goto loop
