@echo off
cd /d "%~dp0"
python -m pip install -r requirements.txt
echo.
echo Cai dat xong. Neu dung trinh duyet "chromium" thi chay them: python -m playwright install chromium
pause
