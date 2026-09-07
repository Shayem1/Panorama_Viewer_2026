@echo off
setlocal
cd /d "%~dp0"
where node >nul 2>nul || (echo NODE MISSING & exit /b 1)
if not exist package.json (call npm.cmd init -y >nul)
echo === installing viewer candidates ===
call npm.cmd install --no-audit --no-fund pannellum marzipano
call npm.cmd ls pannellum marzipano --depth=0
echo === panoViewer availability on npm ===
call npm.cmd view panoViewer version dist-tags.latest
call npm.cmd view @panoviewer/panoviewer version 2>nul || echo (no @panoviewer/panoviewer pkg)
echo DONE
