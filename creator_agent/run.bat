@echo off
rem YUZU Creator Agent を Windows で起動する(run.sh と同じ: 初回は uv で .venv を作る)。
rem 使い方: run.bat            → http://127.0.0.1:8710
rem         run.bat doctor     → 接続の診断
rem uv が無ければ https://docs.astral.sh/uv/ の手順で入れる(PowerShell: irm https://astral.sh/uv/install.ps1 | iex)。
rem YUZU Creator Studio から入れるなら、スタジオの .\setup.bat --agent のほうが簡単(設定も書かれ、画面右上の「エージェント」から開ける)。
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  uv sync --frozen --no-dev
  if errorlevel 1 (
    echo uv sync に失敗しました。uv が入っているか確かめてください。
    exit /b 1
  )
)
".venv\Scripts\python.exe" -m yuzu_agent %*
