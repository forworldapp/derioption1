@echo off
echo Starting Deribit Options Analysis Dashboard...
echo.
echo Port: 8520
echo URL: http://localhost:8520
echo.
streamlit run dashboard.py --server.port 8520
pause
