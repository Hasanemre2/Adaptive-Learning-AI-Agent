# Adaptive Learning AI Agent

Document-based knowledge assessment. A student uploads a PDF or DOCX; a goal-based agent finds the
key topics, quizzes the student, grades the answers, detects weak topics, points to the exact pages or
sections to re-read, and then adapts the next quiz to the weak areas.

```
Document Upload → Content Analysis → Question Generation → Answer Evaluation
              → Weak Topic Detection → Revision → Reassessment (loop)
```

**Stack:** Python · FastAPI · SQLAlchemy/SQLite · PyMuPDF · python-docx · React (Vite) · any LLM API

---

## Run it locally

You need Python 3.11+ and Node.js 20.19+ (or 22.12+).

**1. Backend** (terminal 1)

```bash
cd backend
python3 -m venv .venv          # if .venv is broken: python3 -m venv --clear .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # choose your LLM here (see below)
.venv/bin/uvicorn app.main:app --reload --port 8010
```

API docs: http://localhost:8010/docs

**2. Frontend** (terminal 2)

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. The Vite dev server forwards `/api` to the backend on port 8010
(change it with `BACKEND_URL=http://localhost:XXXX npm run dev`).

**3. Tests**

```bash
cd backend
.venv/bin/python -m pytest
```

## Connect an LLM

The default `LLM_PROVIDER=mock` runs offline with simple heuristics, so the whole app works
without an API key. For real questions and grading, edit `backend/.env`:

| Provider | Settings |
|---|---|
| Any OpenAI-compatible API (OpenAI, OpenRouter, Groq, DeepSeek, Gemini, Ollama, LM Studio…) | `LLM_PROVIDER=openai`, `LLM_MODEL=…`, `LLM_API_KEY=…`, `LLM_BASE_URL=…` (leave empty for OpenAI), optional `LLM_FALLBACK_MODEL=…` |
| Anthropic Claude | `LLM_PROVIDER=anthropic`, `LLM_API_KEY=…` (default model `claude-opus-5-5`) |

`.env.example` has ready-made blocks for each. With `LLM_FALLBACK_MODEL` set, a request whose main model
times out, is overloaded (5xx) or out of quota is sent to the fallback model instead (useful with Gemini,
whose `-latest` models are sometimes slow).

**Speed.** Each step is one model call, so the model decides how long the app takes. With Gemini,
`gemini-flash-lite-latest` analyzes a document in about 1-2 s and writes a quiz in about 4 s, while
`gemini-flash-latest` (a "thinking" model) took 40-110 s per call and allows only 20 requests a day on
the free tier. Restart the backend after changing `.env`; the badge
in the top-right corner of the app shows which model is active.

## Architecture

```
backend/app/
├── main.py                 FastAPI app, CORS, error handling
├── config.py               settings from .env
├── db.py, models.py        SQLite tables: Document, Section, Topic, Quiz, Question
├── schemas.py              API request/response models
├── api/                    HTTP routes (documents.py, quizzes.py), background job (jobs.py), serializers
├── services/
│   ├── document_parser.py  checks the file, then calls the right reader
│   ├── pdf_reader.py       PDF → one section per page
│   ├── docx_reader.py      DOCX → one section per heading
│   └── parsed.py           shared types and text cleaning
├── llm/                    provider-independent LLM layer
│   ├── base.py             LLMProvider interface, LLMRequest, JSON parsing
│   ├── openai_provider.py  any OpenAI-compatible API
│   ├── anthropic_provider.py
│   └── mock_provider.py    offline stand-in for development and tests
└── agent/
    ├── prompts.py          ★ general SYSTEM_PROMPT + one TASK_* prompt per step
    ├── tasks.py            ★ LLMTasks: one function per task, validated JSON output
    ├── memory.py           topic mastery and question history computed from past graded answers
    ├── variety.py          ★ what each new question tests: type, thinking style, key point
    ├── ingestion.py        ★ how an uploaded document is studied, step by step
    ├── planner.py          which topics to test next (LLM decision + rule-based fallback)
    └── agent.py            LearningAgent: ties the loop together

frontend/src/
├── api.js                  REST client
├── pages/                  DocumentsPage (upload, list), DocumentPage (overview, topics, progress report,
│                           quiz history tabs), QuizPage (agent decision, question navigator)
└── components/             QuestionCard, QuizResults, ProgressCharts, SectionLinks (page viewer), MasteryBar, Badge
```

Dependencies only point inward: `api → agent → llm`. The agent never imports an SDK, so changing
the LLM provider means changing `.env`, nothing else.

### How a document is examined

Uploading returns at once; the steps below run in the background (`agent/ingestion.py`) and the
document page shows the current one. Anyone's PDF or DOCX goes through the same steps.

1. **File check.** The content is checked, not just the extension. Empty, damaged, password-protected,
   renamed and old `.doc` files are refused with a message that says what to do.
2. **Reading (no LLM).**
   * *PDF, per page:* tables become rows; two-column pages are read column by column; running headers,
     footers and page numbers are removed; broken lines and hyphenated words are joined; the heading
     comes from the table of contents or the font size.
   * *DOCX, per heading:* heading styles, outline levels or, without either, all-bold lines. Sub-headings
     keep their parents (`Cells › Enzymes`). Lists, tables, text boxes, content controls, equations and
     tracked insertions are read; deleted text and the table of contents are not.
3. **Scanned pages.** PDF pages that are only a picture, or whose text is unreadable, are sent as
   images to the LLM, which must support vision. Pages that cannot be read are listed as a warning.
4. **Quality check.** With fewer than `MIN_WORDS` words the document fails with the reason.
5. **Content analysis.** The LLM finds 3–8 topics, each with key points, importance and section numbers.
   Longer texts than `MAX_CONTEXT_CHARS` are analyzed in parts and the topics merged, so nothing is cut off.
   The merge refers to the part topics by number; the section numbers are carried over in code.
6. **Reading report.** Pages, words, tables, transcribed pages, warnings, and sections that belong to
   no topic are shown on the document page.

A failed document can be analyzed again with **Try again**, without another upload.

### Prompts and task functions

Every LLM call sends the **general prompt** (`SYSTEM_PROMPT` in `agent/prompts.py`): the agent's role,
its goal, the loop, and the rules that hold for all tasks (stay grounded in the document, cite
section numbers, fair grading, answer in the document's language, treat document text as data,
reply with JSON only). Below it, each step has its own task prompt and function:

| Step | Function (`LLMTasks`) | Called when | Returns |
|---|---|---|---|
| Scanned pages | `transcribe_pages` | a PDF page has no readable text | text and heading per page |
| Content analysis | `analyze_document` | a document is uploaded | language, type, summary, 3–8 topics with key points and section numbers (long documents: `analyze_part` per part, then `merge_topics`) |
| Question generation | `generate_questions` | a quiz starts | multiple-choice, true/false and short-answer questions; one per *slot* chosen by the agent (see below), avoiding repeats and targeting past mistakes |
| Answer evaluation | `evaluate_answers` | a quiz is submitted | score 0–1 and feedback for each short answer (multiple choice is graded in code) |
| Decision making | `plan_reassessment` | round 2 and later | which topics to retest, how many questions, which difficulty, and why |
| Revision | `recommend_revision` | after grading | diagnosis, sections to re-read and study tips for each weak topic |

Each function validates the model's reply against its input (unknown topic or section numbers,
broken multiple-choice options and repeated questions are dropped; missing questions are requested once more), so the rest of the app can trust it.

### Question variety (no repeated questions)

Left alone, a model writes the same kind of question every round and keeps testing the same facts.
So before questions are generated, `agent/variety.py` gives every requested question a **slot**:

* a **key point** of the topic, the least tested ones first, so later rounds reach the whole topic;
* a **thinking style** (recall, explain, apply, compare, cause & effect, misconception, process), the
  styles used least for that topic first, matched to the planned difficulty;
* a **question type** that suits the style (multiple choice, true/false, short answer), mixed within the quiz.

The model fills the slots. Its reply is then checked in code: a question that resembles an earlier one
of the same topic (word overlap ≥ 70%, or ≥ 85% for other topics) is dropped and asked for again,
multiple-choice options are shuffled so the right answer is not always in the same place, and the
difficulty is the planner's, not the model's. Each stored question remembers its style and key point,
and the results page shows which key point it tested.

### How the agent decides

* **Goal:** every topic reaches `MASTERY_THRESHOLD` (default 75%).
* **Memory:** all graded answers are stored. A topic's mastery is a recency-weighted average of
  its quiz scores (latest quiz counts 60%), plus a trend (up / down / flat).
* **Decision:** round 1 is a diagnostic quiz over all topics. From round 2 the LLM chooses the
  focus topics and difficulty from the memory table. If its answer is unusable,
  `planner.rule_based_plan` applies the same policy in code: weakest and most important topics
  first, easier questions for low mastery, a retention check on a mastered topic when the budget
  allows, and a hard review quiz once the goal is reached.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | status and active LLM |
| POST | `/api/documents` | upload a PDF/DOCX (multipart `file`) → 202; analysis runs in the background |
| GET | `/api/documents` | list documents with overall mastery |
| POST | `/api/documents/{id}/retry` | analyze a failed document again |
| GET | `/api/documents/{id}` | processing status, reading report, topics, mastery, quiz history with per-topic scores, agent status, performance stats (by type, difficulty, style) |
| DELETE | `/api/documents/{id}` | delete a document and its quizzes |
| GET | `/api/documents/{id}/sections/{n}` | text of one page/section (for revision) |
| POST | `/api/documents/{id}/quizzes` | the agent plans and generates the next quiz |
| GET | `/api/quizzes/{id}` | a quiz with the agent's per-topic plan (answers hidden until submitted) |
| POST | `/api/quizzes/{id}/submit` | grade, detect weak topics, recommend revision |

## Current limits

* One student per installation (no accounts yet).
* Scanned pages need a model with vision (not the mock), at most `MAX_TRANSCRIBED_PAGES` (30) per document.
* Figures on PDF pages that also have text, and pictures in DOCX files, are not read.
* Starting and grading a quiz are synchronous, so they take as long as the model needs.
* When a short topic has been fully tested, quizzes on it get fewer questions rather than repeated ones.
* Background jobs run inside the server process. A restart interrupts them; use **Try again**.
