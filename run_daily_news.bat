@echo off
chcp 65001 >nul
setlocal

:: 统一 Python 的文本编码和标准输出/错误输出编码为 UTF-8
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"

:: ========== 配置区 ==========
set PYTHON=python

:: %~dp0 表示当前 BAT 文件所在目录，因此整个项目可以移动位置
set "ROOT_DIR=%~dp0"
set "SCRIPT_DIR=%ROOT_DIR%scripts"
set "LOG_DIR=%ROOT_DIR%logs"
:: set SCRIPT_DIR=D:\CodeSpaces\PyAutoJobs\scripts
:: set LOG_DIR=D:\CodeSpaces\PyAutoJobs\logs

:: 创建日志目录（如果不存在）
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

:: 获取当前时间作为日志文件名
:: set TIMESTAMP=%date:~0,4%%date:~5,2%%date:~8,2%_%time:~0,2%%time:~3,2%%time:~6,2%
:: set TIMESTAMP=%TIMESTAMP: =0%

:: 最稳妥，Win10/11 通用，纯数字无中文
for /f %%a in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set TIMESTAMP=%%a

echo ======================================== >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo 开始执行时间: %date% %time% >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo ======================================== >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"

:: ========== 执行脚本 ==========
cd /d "%SCRIPT_DIR%"

echo [1/9] 执行 bloomberg_flash_on_china_to_sqlite.py ... >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
"%PYTHON%" "bloomberg_flash_on_china_to_sqlite.py" >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log" 2>&1
if errorlevel 1 (
    echo [错误] bloomberg_flash_on_china_to_sqlite.py 执行失败 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
) else (
    echo [成功] bloomberg_flash_on_china_to_sqlite.py 执行完成 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
)

echo. >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo [2/9] 执行 reuters_flash_on_china_to_sqlite.py ... >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
"%PYTHON%" "reuters_flash_on_china_to_sqlite.py" >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log" 2>&1
if errorlevel 1 (
    echo [错误] reuters_flash_on_china_to_sqlite.py 执行失败 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
) else (
    echo [成功] reuters_flash_on_china_to_sqlite.py 执行完成 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
)

echo. >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo [3/9] 执行 wsj_flash_on_china_to_sqlite.py ... >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
"%PYTHON%" "wsj_flash_on_china_to_sqlite.py" >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log" 2>&1
if errorlevel 1 (
    echo [错误] wsj_flash_on_china_to_sqlite.py 执行失败 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
) else (
    echo [成功] wsj_flash_on_china_to_sqlite.py 执行完成 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
)

echo. >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo [4/9] 执行 ap_news_on_china_to_sqlite.py ... >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
"%PYTHON%" "ap_news_on_china_to_sqlite.py" >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log" 2>&1
if errorlevel 1 (
    echo [错误] ap_news_on_china_to_sqlite.py 执行失败 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
) else (
    echo [成功] ap_news_on_china_to_sqlite.py 执行完成 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
)

echo. >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo [5/9] 执行 economist_china_to_sqlite.py ... >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
"%PYTHON%" "economist_china_to_sqlite.py" >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log" 2>&1
if errorlevel 1 (
    echo [错误] economist_china_to_sqlite.py 执行失败 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
) else (
    echo [成功] economist_china_to_sqlite.py 执行完成 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
)

echo. >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo [6/9] 执行 ft_on_china_to_sqlite.py ... >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
"%PYTHON%" "ft_on_china_to_sqlite.py" >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log" 2>&1
if errorlevel 1 (
    echo [错误] ft_on_china_to_sqlite.py 执行失败 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
) else (
    echo [成功] ft_on_china_to_sqlite.py 执行完成 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
)

echo. >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo [7/9] 执行 nytimes_on_china_to_sqlite.py ... >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
"%PYTHON%" "nytimes_on_china_to_sqlite.py" >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log" 2>&1
if errorlevel 1 (
    echo [错误] nytimes_on_china_to_sqlite.py 执行失败 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
) else (
    echo [成功] nytimes_on_china_to_sqlite.py 执行完成 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
)

echo. >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo [8/9] 执行 wapo_flash_on_china_to_sqlite.py ... >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
"%PYTHON%" "wapo_flash_on_china_to_sqlite.py" >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log" 2>&1
if errorlevel 1 (
    echo [错误] wapo_flash_on_china_to_sqlite.py 执行失败 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
) else (
    echo [成功] wapo_flash_on_china_to_sqlite.py 执行完成 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
)

echo. >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo [9/9] 执行 zaobao_flash_on_china_to_sqlite.py ... >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
"%PYTHON%" "zaobao_flash_on_china_to_sqlite.py" >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log" 2>&1
if errorlevel 1 (
    echo [错误] zaobao_flash_on_china_to_sqlite.py 执行失败 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
) else (
    echo [成功] zaobao_flash_on_china_to_sqlite.py 执行完成 >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
)

echo. >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo 全部完成时间: %date% %time% >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"
echo ======================================== >> "%LOG_DIR%\run_daily_news_%TIMESTAMP%.log"

endlocal