@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在使用 PyInstaller 打包 PhotoCull 独立桌面程序...
python -m PyInstaller --noconfirm --clean --windowed --onedir ^
    --name "PhotoCull" ^
    --collect-all rawpy ^
    --hidden-import exifread ^
    --hidden-import cv2 ^
    --hidden-import PIL ^
    main.py
if errorlevel 1 (
    echo 打包失败，请检查是否已安装 pyinstaller（pip install pyinstaller）
    pause
    exit /b 1
)
echo.
echo 打包完成！可执行文件位于：dist\PhotoCull\PhotoCull.exe
pause
