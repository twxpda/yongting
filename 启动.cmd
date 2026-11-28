@echo off
chcp 65001 >nul
setlocal
set "HERE=%~dp0"
if exist "%HERE%pylibs" set "PYTHONPATH=%HERE%pylibs"
if not defined PYTHONPATH if exist "%HERE%..\pylibs" set "PYTHONPATH=%HERE%..\pylibs"
if exist "%HERE%python\pythonw.exe" (
  start "" "%HERE%python\pythonw.exe" "%HERE%app.py"
  exit /b
)
set "PYW=C:\Users\twxpd\AppData\Local\Programs\Python\Python312\pythonw.exe"
if exist "%PYW%" (
  start "" "%PYW%" "%HERE%app.py"
  exit /b
)
where pythonw >nul 2>&1 && (start "" pythonw "%HERE%app.py" & exit /b)
echo 找不到 Python 3.12，请先安装。
pause
