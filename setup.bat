@echo off
rem ------------------------------------------------------------------
rem  NOTE: this file is saved in Big5 (cp950), NOT UTF-8, on purpose.
rem  cmd.exe mis-reads UTF-8 batch files that contain Chinese text
rem  (lines get cut and run as commands). Keep it Big5 + CRLF.
rem  The next lines are ASCII only: switch the console to cp950 first,
rem  and switch back to the original code page when the script ends.
rem ------------------------------------------------------------------
setlocal EnableExtensions DisableDelayedExpansion
set "OLDCP="
for /f "tokens=*" %%a in ('chcp') do for %%b in (%%a) do set "OLDCP=%%b"
if defined OLDCP set "OLDCP=%OLDCP:.=%"
chcp 950 >nul
rem ==============================================================
rem  AI 平台 一鍵安裝（D-058）
rem  - 選單、系統管理員權限、winget 安裝軟體、重新讀取 PATH 在這裡
rem  - 其餘檢查與設定在 AI_platform\scripts\setup_tasks.py
rem  - 每個選項執行前會先檢查需要的軟體，缺少時直接詢問要不要安裝
rem  - 直接帶選項執行：setup.bat 1（必要項目）、setup.bat A（全部）、setup.bat C（健檢）
rem ==============================================================
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "SELF=%~f0"
set "ROOT=%~dp0"
set "APP=%~dp0AI_platform"
set "TASKS=%~dp0AI_platform\scripts\setup_tasks.py"
set "VENV_PY=%~dp0AI_platform\.venv\Scripts\python.exe"
set "GUIDE=%~dp0docs\guides\setup-windows.md"
set "WG_FLAGS=-e --source winget --accept-package-agreements --accept-source-agreements --silent"
set "PY="
set "WG_EXTRA="
set "ONESHOT="
set "AUTOYES="
set "HANDOFF="
cd /d "%ROOT%"

if not exist "%APP%\scripts\launcher.py" (
    echo [錯誤] 找不到 AI_platform\scripts\launcher.py。
    echo        請把 setup.bat 放在專案根目錄（與 start.bat 同一層）後再執行。
    pause
    goto quit
)

if not "%~1"=="" (
    set "CHOICE=%~1"
    set "ONESHOT=1"
    if /i "%~2"=="/y" set "AUTOYES=1"
    goto dispatch
)

:menu
cls
set "HANDOFF="
echo ==============================================================
echo   AI 平台 一鍵安裝
echo   專案位置：%ROOT%
echo ==============================================================
echo   【必要安裝】讓系統能跑起來的基本項目
echo    1. 一次安裝全部必要項目（2～9 全做，空電腦先選這個）
echo    2. 安裝 Python 3.12
echo    3. 安裝 Node.js LTS
echo    4. 安裝 Visual C++ 執行階段（torch 與 MySQL 需要）
echo    5. 安裝 MySQL，並建立資料庫與帳號（含資料庫遷移）
echo    6. 建立設定檔 .env 與 Master Key
echo    7. 安裝後端套件（.venv）
echo    8. 安裝前端套件（npm）
echo    9. 資料庫遷移
echo.
echo   【進階安裝】選用，不裝也能使用系統
echo   10. 一次安裝全部進階項目（11～13）
echo   11. 安裝 Tesseract OCR（掃描檔 PDF 在本機辨識文字，含繁中語言檔）
echo   12. 下載 Embedding 模型（長文件問答用，約 470MB）
echo   13. 開啟 Windows 長路徑支援（減少套件安裝失敗）
echo.
echo   【搬移資料】換電腦時使用
echo    E. 匯出這台電腦的資料（在舊電腦執行，存成一個資料夾）
echo    I. 匯入舊電腦的資料（在新電腦執行，會一併建立資料庫與帳號）
echo.
echo   【其他】
echo    A. 必要＋進階全部安裝
echo    C. 環境健檢（只檢查，不安裝）
echo    R. 修復：刪除並重新安裝後端與前端套件
echo    H. 常見問題與解法（打開說明文件）
echo    S. 啟動系統（試用模式 mock：start.bat）
echo    L. 啟動系統（正式模式 live：start-live.bat）
echo    0. 離開
echo --------------------------------------------------------------
echo   需要系統管理員權限：1～5、10、11、13、A、I（會跳出 UAC 視窗詢問）。
echo   任何選項缺少需要的軟體時，會直接問你要不要先安裝。
echo --------------------------------------------------------------
set "CHOICE="
set /p "CHOICE=請輸入選項後按 Enter："
if not defined CHOICE goto menu

:dispatch
if /i "%CHOICE%"=="1" goto opt_basic
if /i "%CHOICE%"=="2" goto opt_python
if /i "%CHOICE%"=="3" goto opt_node
if /i "%CHOICE%"=="4" goto opt_vcredist
if /i "%CHOICE%"=="5" goto opt_mysql
if /i "%CHOICE%"=="6" goto opt_env
if /i "%CHOICE%"=="7" goto opt_backend
if /i "%CHOICE%"=="8" goto opt_frontend
if /i "%CHOICE%"=="9" goto opt_migrate
if /i "%CHOICE%"=="10" goto opt_advanced
if /i "%CHOICE%"=="11" goto opt_tesseract
if /i "%CHOICE%"=="12" goto opt_embedding
if /i "%CHOICE%"=="13" goto opt_longpaths
if /i "%CHOICE%"=="A" goto opt_everything
if /i "%CHOICE%"=="E" goto opt_export
if /i "%CHOICE%"=="I" goto opt_import
if /i "%CHOICE%"=="C" goto opt_check
if /i "%CHOICE%"=="R" goto opt_repair
if /i "%CHOICE%"=="H" goto opt_help
if /i "%CHOICE%"=="S" goto opt_start
if /i "%CHOICE%"=="L" goto opt_live
if "%CHOICE%"=="0" goto quit
echo 沒有這個選項：%CHOICE%
if defined ONESHOT goto quit
timeout /t 2 >nul
goto menu

rem ============================================================== 選項

:opt_basic
call :need_admin || goto done
call :title "1. 一次安裝全部必要項目"
call :run_basic || goto failed
call :do_check
echo.
echo ==============================================================
echo   必要項目安裝完成。之後每次使用只要執行 start.bat（或選單 S、L）。
echo   掃描檔 OCR、長文件問答等進階功能，需要時再選 10（或 11～13）。
echo ==============================================================
goto done

:opt_advanced
call :need_admin || goto done
call :title "10. 一次安裝全部進階項目"
call :run_advanced || goto failed
goto done

:opt_everything
call :need_admin || goto done
call :title "A. 必要＋進階全部安裝"
call :install_python || goto failed
call :do_longpaths
call :run_basic || goto failed
call :install_tesseract
call :ask "要現在下載長文件問答的 Embedding 模型嗎？約 470MB" && call :do_embedding
call :do_check
echo.
echo ==============================================================
echo   全部安裝完成。之後每次使用只要執行 start.bat（或選單 S、L）。
echo   若上面健檢還有 [WARN]，照提示的選單編號處理即可。
echo ==============================================================
goto done

:run_basic
rem 必要項目：Python、Visual C++、Node.js、.env、後端、前端、MySQL（含遷移）
call :install_python || exit /b 1
call :install_vcredist || exit /b 1
call :install_node || exit /b 1
call :do_env || exit /b 1
call :do_backend || exit /b 1
call :do_frontend || exit /b 1
call :do_mysql || exit /b 1
exit /b 0

:run_advanced
rem 進階項目：長路徑、Tesseract OCR、Embedding 模型
call :require_python || exit /b 1
call :do_longpaths
call :install_tesseract
call :ask "要現在下載長文件問答的 Embedding 模型嗎？約 470MB" && call :do_embedding
exit /b 0

:opt_python
call :need_admin || goto done
call :title "2. 安裝 Python 3.12"
call :install_python || goto failed
echo.
echo [Python] 檢查 start.bat 使用的 python 指令
%PY% "%TASKS%" python-path
goto done

:opt_node
call :need_admin || goto done
call :title "3. 安裝 Node.js LTS"
call :require_python || goto failed
call :install_node || goto failed
goto done

:opt_mysql
call :need_admin || goto done
call :title "5. 安裝 MySQL 與建立資料庫"
call :require_python || goto failed
call :do_env || goto failed
call :do_mysql || goto failed
goto done

:opt_vcredist
call :need_admin || goto done
call :title "4. 安裝 Visual C++ 執行階段"
call :require_python || goto failed
call :install_vcredist || goto failed
goto done

:opt_tesseract
call :need_admin || goto done
call :title "11. 安裝 Tesseract OCR"
call :require_python || goto failed
call :install_tesseract
goto done

:opt_env
call :title "6. 建立設定檔 .env 與 Master Key"
call :require_python || goto failed
call :do_env || goto failed
goto done

:opt_backend
call :title "7. 安裝後端套件"
call :require_python || goto failed
call :do_backend || goto failed
goto done

:opt_frontend
call :title "8. 安裝前端套件"
call :require_python || goto failed
call :do_frontend || goto failed
goto done

:opt_migrate
call :title "9. 資料庫遷移"
call :require_python || goto failed
call :do_migrate || goto failed
goto done

:opt_embedding
call :title "12. 下載 Embedding 模型"
call :require_python || goto failed
call :do_embedding || goto failed
goto done

:opt_longpaths
call :need_admin || goto done
call :title "13. 開啟 Windows 長路徑支援"
call :require_python || goto failed
call :do_longpaths
goto done

:opt_check
call :require_python || goto failed
call :do_check
goto done

:opt_repair
call :title "R. 修復：重新安裝後端與前端套件"
call :require_python || goto failed
echo 會刪除 AI_platform\.venv 與 AI_platform\frontend\node_modules 後重新安裝。
echo 資料庫、.env、上傳的檔案、模型都不會動。請先關閉 start.bat 的視窗。
choice /c YN /m "確定要繼續嗎"
if errorlevel 2 goto done
echo 指令：%PY% "%TASKS%" repair
%PY% "%TASKS%" repair || goto failed
call :do_backend || goto failed
call :do_frontend || goto failed
goto done

:opt_help
echo 指令：start "" notepad "%GUIDE%"
start "" notepad "%GUIDE%"
if defined ONESHOT goto quit
goto menu

:opt_start
call :start_prereqs || goto failed
echo 指令：call "%ROOT%start.bat"
call "%ROOT%start.bat"
chcp 950 >nul
rem ^ start.bat switches the console to 65001; switch back before reading more Big5 lines
goto done

:opt_live
call :start_prereqs || goto failed
echo 指令：call "%ROOT%start-live.bat"
call "%ROOT%start-live.bat"
chcp 950 >nul
rem ^ start.bat switches the console to 65001; switch back before reading more Big5 lines
goto done

:opt_export
call :title "E. 匯出這台電腦的資料（舊電腦）"
call :require_python || goto failed
echo 指令：%PY% "%TASKS%" export
%PY% "%TASKS%" export || goto failed
goto done

:opt_import
call :need_admin || goto done
call :title "I. 匯入舊電腦的資料（新電腦）"
call :require_python || goto failed
echo 指令：%PY% "%TASKS%" import-prepare
%PY% "%TASKS%" import-prepare || goto failed
echo.
echo [匯入 2/3] 確認 MySQL、資料庫與帳號（等同選單 5）
call :do_mysql || goto failed
echo.
echo 指令："%VENV_PY%" "%TASKS%" import-data
"%VENV_PY%" "%TASKS%" import-data || goto failed
echo.
echo [資料庫遷移] 舊資料庫版本較舊時，補到目前程式需要的結構
echo 指令："%VENV_PY%" "%TASKS%" migrate
"%VENV_PY%" "%TASKS%" migrate || goto failed
call :do_check
echo.
echo ==============================================================
echo   匯入完成。用 start-live.bat（選單 L）打開，確認對話紀錄與金鑰管理都正常。
echo   確認沒問題後，請刪除匯出資料夾：裡面的 .env 含有 Master Key。
echo ==============================================================
goto done

rem ============================================================== 安裝軟體（winget）

:install_python
call :detect_python
if defined PY (
    echo [OK] 已安裝 Python：%PY%
    exit /b 0
)
call :need_admin_now || exit /b 1
echo [Python] 用 winget 安裝 Python 3.12（安裝給所有使用者並加入 PATH）
set "WG_EXTRA=--scope machine --override "/quiet InstallAllUsers=1 PrependPath=1 Include_launcher=1 Include_test=0""
call :winget_install Python.Python.3.12
set "WG_EXTRA="
call :detect_python
if defined PY (
    echo [OK] 使用 Python：%PY%
    exit /b 0
)
echo [錯誤] Python 安裝後仍然找不到。
echo        請到 https://www.python.org/downloads/windows/ 下載 Python 3.12（64 位元），
echo        安裝第一個畫面務必勾選「Add python.exe to PATH」，裝完關掉這個視窗重新執行 setup.bat。
exit /b 1

:install_node
echo.
echo [Node.js] 檢查（前端需要 v18 以上）
%PY% "%TASKS%" need node
if not errorlevel 1 exit /b 0
call :need_admin_now || exit /b 1
call :winget_install OpenJS.NodeJS.LTS
%PY% "%TASKS%" need node
if not errorlevel 1 exit /b 0
echo [錯誤] Node.js 仍然無法使用。
echo        請到 https://nodejs.org 下載 LTS 版安裝，裝完關掉這個視窗再重新執行 setup.bat。
echo        若你用 nvm 管理 Node，請以系統管理員執行 nvm install lts 與 nvm use lts。
exit /b 1

:install_vcredist
echo.
echo [Visual C++] 檢查執行階段（torch 與 MySQL 需要）
%PY% "%TASKS%" need vcredist
if not errorlevel 1 exit /b 0
call :need_admin_now || exit /b 1
call :winget_install Microsoft.VCRedist.2015+.x64
%PY% "%TASKS%" need vcredist
if not errorlevel 1 exit /b 0
echo [錯誤] Visual C++ 執行階段仍然找不到。
echo        請搜尋「Microsoft Visual C++ 可轉散發套件 最新版本」下載 X64 版安裝後重開機。
exit /b 1

:install_mysql_server
rem 回傳 0：MySQL 已安裝（可能還沒有服務，交給 setup_tasks.py mysql 處理）
%PY% "%TASKS%" mysql-status
if not errorlevel 10 exit /b 0
if errorlevel 11 exit /b 0
call :need_admin_now || exit /b 1
echo [MySQL] 這台電腦沒有 MySQL，用 winget 安裝 Oracle.MySQL
call :winget_install Oracle.MySQL
%PY% "%TASKS%" mysql-status
if not errorlevel 10 exit /b 0
if errorlevel 11 exit /b 0
echo [錯誤] MySQL 安裝後仍然找不到。
echo        可以到 https://dev.mysql.com/downloads/mysql/ 手動安裝 MySQL Server，
echo        連接埠用 3306，完成後再執行一次選單 5。
exit /b 1

:install_tesseract
echo.
echo [Tesseract OCR] 掃描檔 OCR 用（選用，沒裝不影響其他功能）
%PY% "%TASKS%" need tesseract
if not errorlevel 1 goto tess_langs
call :need_admin_now || exit /b 0
call :winget_install UB-Mannheim.TesseractOCR
:tess_langs
echo 指令：%PY% "%TASKS%" tesseract
%PY% "%TASKS%" tesseract
exit /b 0

rem ============================================================== 設定與套件（缺少前置軟體時直接詢問安裝）

:do_longpaths
echo.
echo [長路徑] Windows 長路徑支援
%PY% "%TASKS%" longpaths
exit /b 0

:do_env
echo.
echo [設定檔] .env 與 Master Key
echo 指令：%PY% "%TASKS%" env
%PY% "%TASKS%" env
exit /b %ERRORLEVEL%

:do_backend
call :prereq_vcredist || exit /b 1
call :prereq_longpaths
echo.
echo [後端] Python 虛擬環境與套件
echo 指令：%PY% "%TASKS%" backend
%PY% "%TASKS%" backend
set "BE_RC=%ERRORLEVEL%"
if "%BE_RC%"=="0" exit /b 0
if not "%BE_RC%"=="31" exit /b %BE_RC%
rem 31 = 套件載入時缺 DLL（Visual C++ 執行階段）
echo.
echo 後端套件載入失敗，原因是缺少 Visual C++ 執行階段。
call :ask "現在安裝 Visual C++ 執行階段，然後重試嗎" || exit /b 1
call :install_vcredist || exit /b 1
%PY% "%TASKS%" backend
exit /b %ERRORLEVEL%

:do_frontend
call :prereq_node || exit /b 1
echo.
echo [前端] npm 套件
echo 指令：%PY% "%TASKS%" frontend
%PY% "%TASKS%" frontend
exit /b %ERRORLEVEL%

:do_mysql
call :prereq_vcredist || exit /b 1
call :install_mysql_server || exit /b 1
rem 建資料庫要用 PyMySQL（後端套件裡有）
call :prereq_backend || exit /b 1
echo.
echo [MySQL] 啟動服務、建立資料庫與帳號、寫入 .env
echo 指令："%VENV_PY%" "%TASKS%" mysql
"%VENV_PY%" "%TASKS%" mysql || exit /b 1
echo.
echo [MySQL] 資料庫遷移
echo 指令："%VENV_PY%" "%TASKS%" migrate
"%VENV_PY%" "%TASKS%" migrate
exit /b %ERRORLEVEL%

:do_migrate
call :prereq_backend || exit /b 1
call :prereq_database || exit /b 1
echo 指令："%VENV_PY%" "%TASKS%" migrate
"%VENV_PY%" "%TASKS%" migrate
exit /b %ERRORLEVEL%

:do_embedding
call :prereq_backend || exit /b 1
echo 指令："%VENV_PY%" "%APP%\scripts\launcher.py" --download-embedding-model
"%VENV_PY%" "%APP%\scripts\launcher.py" --download-embedding-model
exit /b %ERRORLEVEL%

:do_check
echo.
echo 指令：%PY% "%TASKS%" check
%PY% "%TASKS%" check
exit /b 0

rem ============================================================== 前置檢查：缺少就問要不要安裝

:require_python
call :detect_python
if defined PY exit /b 0
echo.
echo 這個選項需要 Python 3.10 ～ 3.13，但這台電腦還沒有安裝。
call :ask "現在安裝 Python 3.12 嗎" || exit /b 1
call :install_python
exit /b %ERRORLEVEL%

:prereq_node
%PY% "%TASKS%" need node >nul 2>&1
if not errorlevel 1 exit /b 0
echo.
%PY% "%TASKS%" need node
echo 前端套件需要 Node.js v18 以上。
call :ask "現在安裝 Node.js LTS 嗎" || exit /b 1
call :install_node
exit /b %ERRORLEVEL%

:prereq_vcredist
%PY% "%TASKS%" need vcredist >nul 2>&1
if not errorlevel 1 exit /b 0
echo.
%PY% "%TASKS%" need vcredist
echo 後端套件 torch 與 MySQL 都需要 Visual C++ 執行階段。
call :ask "現在安裝 Visual C++ 執行階段嗎" || exit /b 1
call :install_vcredist
exit /b %ERRORLEVEL%

:prereq_longpaths
rem 長路徑沒開不一定會失敗，所以只詢問、不擋下
%PY% "%TASKS%" need longpaths >nul 2>&1
if not errorlevel 1 exit /b 0
echo.
echo Windows 長路徑支援沒有開啟，部分套件路徑很長時會安裝失敗。
call :ask "現在開啟嗎（需要系統管理員，開啟後建議重開機）" || exit /b 0
call :need_admin_now || exit /b 0
call :do_longpaths
exit /b 0

:prereq_backend
%PY% "%TASKS%" need backend >nul 2>&1
if not errorlevel 1 exit /b 0
echo.
%PY% "%TASKS%" need backend
echo 這一步需要先安裝後端套件（第一次約 5 ～ 15 分鐘）。
call :ask "現在安裝後端套件嗎" || exit /b 1
call :do_backend
exit /b %ERRORLEVEL%

:prereq_database
rem 有 .venv 就用它（可以試登入資料庫），沒有就用系統的 Python 只檢查服務與 .env
set "DBPY=%PY%"
if exist "%VENV_PY%" set "DBPY="%VENV_PY%""
%DBPY% "%TASKS%" need database >nul 2>&1
if not errorlevel 1 exit /b 0
echo.
%DBPY% "%TASKS%" need database
echo 資料庫還沒準備好（MySQL 沒安裝、沒啟動，或還沒建立資料庫與帳號）。
call :ask "現在執行選單 5（安裝 MySQL 並建立資料庫）嗎" || exit /b 1
call :need_admin_now || exit /b 1
call :do_env || exit /b 1
call :do_mysql
exit /b %ERRORLEVEL%

:start_prereqs
call :require_python || exit /b 1
%PY% "%TASKS%" python-path >nul 2>&1
if errorlevel 1 (
    %PY% "%TASKS%" python-path
    echo start.bat 會直接呼叫 python 指令，請先依上面的說明處理後再啟動。
    exit /b 1
)
call :prereq_node || exit /b 1
call :prereq_vcredist || exit /b 1
if not exist "%APP%\.env" call :do_env
call :prereq_database || exit /b 1
exit /b 0

rem ============================================================== 共用

:title
echo.
echo ==============================================================
echo   %~1
echo ==============================================================
exit /b 0

:ask
rem 回傳 0 = 是；從提升權限的視窗接手時（/y）自動回答是
if defined AUTOYES (
    echo %~1：自動回答「是」
    exit /b 0
)
choice /c YN /m "%~1"
if errorlevel 2 exit /b 1
exit /b 0

:is_admin
rem fltmc 只有系統管理員能執行，用來判斷目前是否已有權限
fltmc >nul 2>&1
exit /b %ERRORLEVEL%

:need_admin
rem 選單上標示需要系統管理員的選項，一開始就要求權限
call :is_admin && exit /b 0
set "ELEV_ARGS=%CHOICE%"
call :elevate
exit /b 1

:need_admin_now
rem 執行到一半才發現要安裝軟體：用系統管理員重開同一個選項，並自動回答「是」
call :is_admin && exit /b 0
echo 安裝軟體需要系統管理員權限。
set "ELEV_ARGS=%CHOICE% /y"
call :elevate
exit /b 1

:elevate
echo.
echo 正在以系統管理員身分重新開啟 setup.bat（請在 UAC 視窗按「是」）...
echo 指令：powershell Start-Process "%SELF%" -ArgumentList "%ELEV_ARGS%" -Verb RunAs
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Start-Process -FilePath $env:SELF -ArgumentList $env:ELEV_ARGS -Verb RunAs -ErrorAction Stop } catch { exit 1 }"
if errorlevel 1 (
    echo [錯誤] 沒有取得系統管理員權限。也可以對 setup.bat 按右鍵，選「以系統管理員身分執行」。
    exit /b 1
)
echo 已在新視窗繼續，這個視窗可以關閉。
set "HANDOFF=1"
exit /b 0

:detect_python
set "PY="
for %%V in (3.12 3.11 3.10 3.13) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
    )
)
if defined PY exit /b 0
python -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] < (3, 14) else 1)" >nul 2>&1 && set "PY=python"
exit /b 0

:winget_install
call :ensure_winget || exit /b 1
echo 指令：winget install --id %~1 %WG_FLAGS% %WG_EXTRA%
winget install --id %~1 %WG_FLAGS% %WG_EXTRA%
set "WG_RC=%ERRORLEVEL%"
call :refresh_path
if "%WG_RC%"=="0" exit /b 0
rem -1978335189 = 已安裝且沒有可用更新；-1978335135 = 已安裝
if "%WG_RC%"=="-1978335189" exit /b 0
if "%WG_RC%"=="-1978335135" exit /b 0
if "%WG_RC%"=="3010" (
    echo [注意] %~1 安裝完成，但需要重新開機才會完全生效。
    exit /b 0
)
echo [WARN] winget 回傳代碼 %WG_RC%（%~1）。接下來會再檢查一次是否已可使用。
echo        常見原因與解法見選單 H「共通問題」。
exit /b 0

:ensure_winget
where winget >nul 2>&1 && exit /b 0
if exist "%LOCALAPPDATA%\Microsoft\WindowsApps\winget.exe" (
    set "PATH=%PATH%;%LOCALAPPDATA%\Microsoft\WindowsApps"
    exit /b 0
)
echo [winget] 找不到 winget，嘗試註冊「應用程式安裝程式」...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Add-AppxPackage -RegisterByFamilyName -MainPackage Microsoft.DesktopAppInstaller_8wekyb3d8bbwe" >nul 2>&1
where winget >nul 2>&1 && exit /b 0
echo [錯誤] 這台電腦沒有 winget（Windows 10 1809 以上才有）。
echo        請打開 Microsoft Store 搜尋「應用程式安裝程式」（App Installer）安裝或更新，
echo        或到 https://aka.ms/getwinget 下載，完成後重新執行 setup.bat。
echo        也可以手動安裝：Python 3.12（勾選 Add to PATH）、Node.js LTS、MySQL Server 8.4。
exit /b 1

:refresh_path
rem winget 安裝的新程式要重新讀取 PATH 才找得到，不必關掉視窗
set "NEWPATH="
for /f "usebackq delims=" %%P in (`powershell -NoProfile -ExecutionPolicy Bypass -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"`) do set "NEWPATH=%%P"
if defined NEWPATH set "PATH=%NEWPATH%"
set "NEWPATH="
exit /b 0

:failed
if defined HANDOFF goto done
echo.
echo ==============================================================
echo   [失敗] 上面的步驟沒有完成，請依訊息處理後再執行一次。
echo   詳細紀錄：AI_platform\logs\setup-日期.log
echo   各步驟的常見問題與解法：docs\guides\setup-windows.md（選單 H 可直接打開）
echo ==============================================================
goto done

:done
echo.
if defined ONESHOT (
    pause
    goto quit
)
pause
goto menu

:quit
if defined OLDCP chcp %OLDCP% >nul 2>&1
endlocal
exit /b 0
