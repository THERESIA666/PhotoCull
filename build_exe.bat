@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在使用 PyInstaller 打包单文件独立版 PhotoCull.exe...
python -m PyInstaller --noconfirm --clean --windowed --onefile ^
    --name "PhotoCull" ^
    --collect-all rawpy ^
    --hidden-import exifread ^
    --hidden-import cv2 ^
    --hidden-import PIL ^
    --exclude-module scipy ^
    --exclude-module pandas ^
    --exclude-module matplotlib ^
    --exclude-module skimage ^
    --exclude-module pygame ^
    --exclude-module torch ^
    --exclude-module tensorflow ^
    --exclude-module sklearn ^
    --exclude-module sympy ^
    --exclude-module lxml ^
    --exclude-module IPython ^
    --exclude-module jupyter ^
    --exclude-module notebook ^
    --exclude-module tkinter ^
    --exclude-module PySide6 ^
    --exclude-module PyQt5 ^
    --exclude-module pytest ^
    --exclude-module numba ^
    --exclude-module dask ^
    --exclude-module bokeh ^
    main.py
if errorlevel 1 (
    echo 打包失败，请检查是否已安装 pyinstaller（pip install pyinstaller）
    pause
    exit /b 1
)
echo.
echo 打包完成！单文件可执行程序位于：dist\PhotoCull.exe
pause
