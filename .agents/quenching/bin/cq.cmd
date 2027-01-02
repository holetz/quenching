@echo off
rem cq launcher for a Windows PATH: runs ..\..\..\quenching\assets\bin\cq with Python and hands back its exit code.
setlocal
if not defined NoDefaultCurrentDirectoryInExePath set "NoDefaultCurrentDirectoryInExePath=quenching"
set "CQ=%~dp0..\..\..\quenching\assets\bin\cq"
where $PATH:py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py -3 "%CQ%" %*
) else (
  python "%CQ%" %*
)
exit /b %ERRORLEVEL%
