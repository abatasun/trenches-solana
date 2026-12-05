@echo off
REM [K232 05/12] Start manual engine SOL — task scheduler macet "Running" tapi
REM tak menyalakan python (window cmd /K mati). Jalankan RUN_SOLANA.bat dlm
REM window terpisah via start, detached dari sesi ini.
cd /d D:\bots\trenches-solana
start "RegimeSOL-K232" /min cmd /c "RUN_SOLANA.bat"
echo started
