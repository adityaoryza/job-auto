@echo off
setlocal
cd /d "%~dp0"
title Job-Auto Studio

echo ========================================================
echo   Job-Auto Studio - Windows Launcher
echo ========================================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [!] Python belum terinstall di komputer ini.
    echo     Browser akan membuka halaman download Python.
    echo     Saat install, PASTIKAN centang "Add Python to PATH".
    echo.
    start "" "https://www.python.org/downloads/"
    pause
    exit /b 1
)

if not exist "profile.json" (
    if exist "profile.example.json" (
        copy "profile.example.json" "profile.json" >nul
        echo [OK] profile.json dibuat dari contoh.
    )
)

if not exist "resumes" mkdir "resumes"

python -c "import playwright" >nul 2>&1
if errorlevel 1 (
    echo [Setup pertama kali] Menginstall Playwright... mohon tunggu 1-2 menit.
    python -m pip install --quiet -r requirements.txt
    if errorlevel 1 (
        echo [!] Gagal install Playwright. Cek koneksi internet lalu coba lagi.
        pause
        exit /b 1
    )
)

echo.
echo [OK] Membuka Job-Auto Studio di browser (http://127.0.0.1:8765)...
echo      Jangan tutup jendela hitam ini selama memakai aplikasi.
echo.

start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8765"
python job_auto.py studio
pause
