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

## 📑 Contents

1. [Highlights](#-highlights)
2. [API](#-api)
3. [Architecture](#-architecture)
4. [The request pipeline](#-the-request-pipeline)
5. [The AI part: compiling the desk's English](#-the-ai-part-compiling-the-desks-english)
6. [Making the LLM safe for a live bank](#-making-the-llm-safe-for-a-live-bank)
7. [Facts and features](#-facts-and-features)
8. [Rule engine](#-rule-engine)
9. [Ledger, holds and analyst verdicts](#-ledger-holds-and-analyst-verdicts)
10. [Validation and errors](#-validation-and-errors)
11. [Project structure](#-project-structure)
12. [Run locally](#-run-locally)
13. [Configuration](#-configuration)
14. [Tests](#-tests)
15. [Deployment](#-deployment)
16. [Team](#-team)
17. [AI tools used](#-ai-tools-used)
