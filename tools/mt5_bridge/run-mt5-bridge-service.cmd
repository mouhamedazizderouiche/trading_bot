@echo off
cd /d "C:\xau-trading-platform"
"C:\xau-trading-platform\tools\mt5_bridge\.venv\Scripts\python.exe" -u "C:\xau-trading-platform\tools\mt5_bridge\mt5_auto_bridge.py" >> "C:\xau-trading-platform\tools\mt5_bridge\mt5_bridge.log" 2>> "C:\xau-trading-platform\tools\mt5_bridge\mt5_bridge.err.log"
