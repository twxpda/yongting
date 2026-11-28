@echo off
chcp 65001 >nul
setlocal
rem 泳听 打包脚本：双击本文件，出绿色版到 ..\发布\泳听，并压成 泳听-v1.0.2.zip
set "HERE=%~dp0"
set "WS=%HERE%.."
set "PY=C:\Users\twxpd\AppData\Local\Programs\Python\Python312\python.exe"
set "PYTHONPATH=%WS%\pylibs"
if not exist "%PY%" ( echo 找不到 Python 3.12 & pause & exit /b 1 )

echo [1/4] 结束正在运行的旧实例...
taskkill /IM 泳听.exe /F >nul 2>&1

echo [2/4] 打包 (PyInstaller onedir)...
"%PY%" -m PyInstaller --noconfirm --clean --onedir --windowed --noupx ^
  --name "泳听" ^
  --icon "%HERE%icons\app.ico" ^
  --version-file "%HERE%version_info.txt" ^
  --add-data "%HERE%帮助.html;." ^
  --add-data "%HERE%icons;icons" ^
  --add-data "%HERE%THIRD-PARTY-NOTICES.md;." ^
  --exclude-module tkinter --exclude-module unittest --exclude-module pydoc ^
  --distpath "%WS%\发布" --workpath "%WS%\build_tmp" --specpath "%WS%\build_tmp" ^
  "%HERE%app.py"
if errorlevel 1 ( echo 打包失败 & pause & exit /b 1 )

echo [3/4] 放入 ffmpeg、说明和许可证...
if not exist "%WS%\发布\泳听\bin" mkdir "%WS%\发布\泳听\bin"
if exist "%HERE%bin\ffmpeg.exe" copy /y "%HERE%bin\ffmpeg.exe" "%WS%\发布\泳听\bin\" >nul
for %%F in (帮助.html 说明ReadMe.txt LICENSE README.md CHANGELOG.md THIRD-PARTY-NOTICES.md) do (
  if exist "%HERE%%%F" copy /y "%HERE%%%F" "%WS%\发布\泳听\" >nul
)

echo [4/4] 压缩发布包...
"%PY%" "%HERE%make_zip.py" "%WS%\发布\泳听" "%WS%\发布\泳听-v1.0.2.zip"
if errorlevel 1 ( echo 压缩失败 & pause & exit /b 1 )

echo.
echo 完成：
echo   绿色版目录：%WS%\发布\泳听
echo   发布包：    %WS%\发布\泳听-v1.0.2.zip
pause
