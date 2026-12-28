# Research Assistant

A human-supervised, multi-agent system for literature review and research gap identification, built with React and FastAPI.

## Features

- Six agents: search, screening, extraction, comparison, research gap and verification
- Human review of uncertain papers and final approval of research gaps
- Quote checking against paper abstracts
- Comparison with a single LLM
- Markdown export

## Tech stack

- **Frontend:** React (Vite)
- **Backend:** Python, FastAPI
- **LLM:** Google Gemini (OpenAI-compatible API)
- **Paper sources:** arXiv, OpenAlex (optional)

## Project structure

```
backend/
  app/            agents, pipeline, LLM client, paper sources, API
  tests/
  requirements.txt
frontend/
  src/            App.jsx, main.jsx, styles.css
```

## Setup

You need Python, Node.js and a Gemini API key from [Google AI Studio](https://aistudio.google.com/).

### Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate        # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Create `backend/.env`:

```env
LLM_API_KEY=your_key_here
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_MODEL=gemini-3.1-flash-lite
LLM_MIN_INTERVAL=5
OPENALEX_API_KEY=
```

Start the server:

```bash
uvicorn app.main:app --reload
```

### Frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173.

## Limitations

- Reads abstracts only, not full papers.
- Research gaps are suggestions and need to be checked against the original papers.
- The single-LLM comparison is not yet a controlled experiment (token budgets differ and the same model acts as judge).
