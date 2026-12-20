@echo off
REM Track Stocks - Streamlit + CrewAI (5 agents)
REM Core app installs on any Python. CrewAI live mode requires Python 3.11/3.12 - see README.
if not exist .env copy .env.example .env
python -m pip install -r requirements.txt
echo Installing CrewAI (optional, needs Python 3.11/3.12 + LLM key in .env)... failure is OK, app uses fallback engine.
python -m pip install -r requirements-crewai.txt
python -m streamlit run app.py
