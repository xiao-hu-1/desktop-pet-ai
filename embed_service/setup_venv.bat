@echo off
cd /d "%~dp0"
echo Creating virtual environment...
python -m venv venv
echo Installing dependencies...
venv\Scripts\pip install flask sentence-transformers -q
echo Done! Run: venv\Scripts\python embedding_server.py
pause
