<div align="center">

# 🌙 Night Watch

### A real-time fraud rule engine for Byte City Bank, with an LLM that turns the risk desk's spoken-English rules into exact rules, live

**Byte City AI Hackathon · RUET CSE Fest 2K27 · Mission 01 (online preliminary)**

**Team Epoch Zero**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)
![Gemini](https://img.shields.io/badge/LLM-Gemini-8E75B2?logo=googlegemini&logoColor=white)
![Render](https://img.shields.io/badge/Hosted_on-Render-46E3B7?logo=render&logoColor=black)
![Tests](https://img.shields.io/badge/tests-19%2F19_scenarios_·_7%2F7_Night_0-brightgreen)

**Live service:** https://nightwatch-fraud-engine.onrender.com

</div>

---

Night Watch is one HTTP service. It takes in the events of many simulated banking nights at the same time and keeps each night's bank state: balances, holds, freezes and history. It turns the risk desk's **plain-English fraud rules** into exact JSON rules with an LLM, and returns the one correct decision for every event within the 8-second limit.
