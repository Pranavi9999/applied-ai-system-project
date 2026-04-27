# PawPal+ — AI-Powered Pet Care Scheduler

A Streamlit app that helps pet owners build a personalized daily care plan and understand *why* each task matters - powered by Retrieval-Augmented Generation (RAG) with Google Gemini.

---

## Original Project (Modules 1–3)

**PawPal+** began as a rule-based pet care scheduling assistant built across Modules 1–3. The original goal was to help a busy pet owner stay consistent with daily care routines by letting them enter their pet's info, add care tasks, and automatically generate a prioritized daily schedule. It could sort tasks by time slot, resolve priority ties, detect scheduling conflicts, handle recurring tasks (daily/weekly), and warn when tasks overflowed the owner's available hours - all through a Streamlit web interface backed by clean Python data classes.

---

## What This Project Does and Why It Matters

Managing pet care is easy to forget and hard to prioritize when life is busy. PawPal+ solves this by doing two things:

1. **Scheduling** — It takes a list of care tasks (walks, feeding, grooming, vet visits, etc.) and builds a conflict-free daily plan respecting the owner's available hours and each task's priority.
2. **Explaining** — It uses AI to tell the owner *why* each task matters, grounded in species- and age-specific pet care facts retrieved from a local knowledge base — not just generic advice.

The result is a tool that feels like a knowledgeable pet care advisor, not just a to-do list.

---

## Architecture Overview

PawPal+ is organized into four layers that work together in a single user interaction. The **Streamlit UI** (`app.py`) is the entry point — it collects the owner's name, pet profile, and care tasks, then displays the finished schedule and AI output. Beneath it, the **Scheduler** (`pawpal_system.py`) handles all deterministic logic: sorting tasks by time slot, building a conflict-free daily plan within the owner's available hours, and surfacing any overlapping tasks as warnings. When the owner clicks "Explain with AI," control passes to the **RAG layer** — `PetCareRAG` queries `PET_CARE_KB`, a structured knowledge base of species- and age-specific care facts, and returns only the subset that applies to this particular pet. Those retrieved facts, combined with the built schedule, are sent as a single prompt to **Gemini 2.0 Flash**, which generates a plain-English explanation grounded in real domain knowledge rather than generic training data. The explanation is then displayed back in the UI alongside an expandable view of exactly which facts were retrieved, keeping the AI's reasoning transparent to the owner.

### System Diagram
The diagram is visible in the final_uml.png file

## Setup Instructions

### Prerequisites

- Python 3.10+
- A free Gemini API key from [Google AI Studio](https://aistudio.google.com)

### 1. Clone the repository

```bash
git clone <your-repo-url>
cd applied-ai-system-project
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

`requirements.txt` includes:
```
streamlit>=1.30
pytest>=7.0
google-genai>=1.0
```

### 3. Set your Gemini API key

**PowerShell (Windows):**
```powershell
$env:GEMINI_API_KEY = "your-key-here"
```

**bash / zsh (Mac/Linux):**
```bash
export GEMINI_API_KEY="your-key-here"
```

### 4. Run the app

```bash
streamlit run app.py
```

The app opens automatically at `http://localhost:8501`.

### 5. Run the tests (optional)

```bash
python -m pytest tests/ -v
```

---

## Sample Interactions

### Example 1 — Adult dog, daily routine

**Input:**
- Owner: Jordan, available 8am–8pm
- Pet: Buddy, dog, age 2
- Tasks added: Morning walk (30 min, high, morning), Feeding (10 min, high, morning), Evening walk (30 min, high, evening)

**Schedule generated:**
```
08:00  [HIGH] Morning walk    (Buddy, 30 min)
08:30  [HIGH] Feeding         (Buddy, 10 min)
17:00  [HIGH] Evening walk    (Buddy, 30 min)
```

**AI explanation (retrieved facts: dog/general):**
> Buddy's schedule is well-balanced and covers the essentials for a healthy adult dog. The back-to-back morning walk and feeding follow best practice — dogs do better eating after light exercise rather than before. The 30-minute walks meet the daily minimum of exercise that dogs need to prevent obesity and anxiety. The evening walk spaces activity across the day, which supports both physical health and mental stimulation. You're setting Buddy up for a calm, consistent routine — keep it up!

---

### Example 2 — Senior cat

**Input:**
- Owner: Jordan, available 8am–8pm
- Pet: Luna, cat, age 12
- Tasks added: Feeding (10 min, high, morning), Litter box cleaning (10 min, medium, morning), Playtime (15 min, medium, afternoon)

**Schedule generated:**
```
08:00  [HIGH]   Feeding              (Luna, 10 min)
08:10  [MEDIUM] Litter box cleaning  (Luna, 10 min)
13:00  [MEDIUM] Playtime             (Luna, 15 min)
```

**AI explanation (retrieved facts: cat/general + cat/senior):**
> Luna's schedule covers the three pillars that matter most for a senior cat: nutrition, hygiene, and mental engagement. At 12 years old, Luna falls in the senior category, which means her kidneys are working harder — keeping the litter box clean and monitoring her output daily is one of the earliest ways to catch kidney disease before it becomes serious. The afternoon playtime is short but important; even 10–15 minutes of interactive play reduces stress and keeps her mind sharp as she ages. Cats at this stage hide discomfort well, so the regularity of this routine also makes it easier to notice when something is off.

---

## Design Decisions

### Why RAG instead of plain prompting?

A plain prompt like "explain this schedule for a cat" would produce generic cat advice regardless of Luna's actual age or health risks. By retrieving species- and age-specific facts first and injecting them into the prompt, the AI's explanation is anchored to what actually applies to *this* pet. The retrieved facts are also shown to the user in an expander, making the AI's reasoning transparent rather than a black box.

### Why Gemini 2.0 Flash?

Gemini 2.0 Flash is available on Google AI Studio's free tier (1,500 requests/day, 1M tokens/minute), which removes the cost barrier entirely for development and portfolio demonstration. The model is fast enough for an interactive Streamlit app and capable enough for the explanation task without over-engineering.

### Trade-offs
- Retrieval by species + age only: Predictable, no hallucinated facts. Doesn't account for breed, health conditions, or preferences
- Free-tier Gemini model: No cost, Rate-limited, slower than paid tiers 

---

### Test results

**22 out of 22 tests pass** across three reliability layers:


- Core behavior: `mark_complete`, `add_task` - 2/2 passed 
- Scheduling logic: sorting, recurrence, conflict detection - 14/14 passed 
- RAG retrieval: fact count, age groups, fallback, deduplication - 6/6 passed 


### How reliability is measured

**Automated tests (deterministic layer):** The scheduler and RAG retrieval are fully deterministic, so they can be unit-tested directly. The 6 RAG tests verify that `PetCareRAG.retrieve()` returns the right number of facts for each species and age group, never duplicates a fact, and falls back gracefully when the species is unknown. 

**Logging (AI layer):** Because Gemini's output is non-deterministic, `PawPalAI` logs every step to the console — how many facts were retrieved, the prompt length sent to Gemini, the response length received, and any API errors. This makes failures traceable: if the AI returns a bad explanation, you can check the log to see whether the retrieval step or the generation step was the problem.

**Error handling:** If the Gemini API call fails (bad key, rate limit, network error), the app returns a clear message — `"AI explanation unavailable — API error: ..."` — instead of crashing. The error is also logged so it can be diagnosed.

**Human review:** The UI exposes exactly which facts were retrieved in an expandable panel before the AI explanation is shown. This lets the owner verify the AI was given sensible context, acting as a lightweight human-in-the-loop check on every interaction.

---

## Responsible AI Reflection

**Limitations:** The knowledge base covers only four species and uses hardcoded age thresholds that ignore breed size. Facts were written by the developer, not a veterinarian, so inaccuracies are possible. Gemini's output is non-deterministic, so the same schedule can produce different explanations on different runs.

**Misuse:** An owner could mistake the AI's confident tone for actual veterinary advice. A disclaimer ("This is not veterinary advice") and a prompt instruction to recommend professional consultation for health concerns would reduce this risk.

**Surprising testing result:** Passing the RAG unit tests does not mean Gemini actually uses the retrieved facts — it occasionally gave correct-sounding responses that were not clearly grounded in the retrieved context. RAG prevents hallucination about absent information, but it cannot force the model to cite what it was given.

**AI collaboration:** Claude suggested testing the inputs to the AI (what facts were retrieved) rather than the non-deterministic output — a key insight that shaped the test suite. On the other hand, Claude initially recommended the deprecated `google-generativeai` package instead of the current `google-genai`, which I only caught from a terminal warning. AI advice on library versions should always be verified.

---

## Reflection

Building PawPal+ taught me that the most important decision in an AI-powered app is not which model to use — it is what information you give the model to work with. A powerful model given vague context produces vague answers. A simpler model given well-structured, domain-specific context produces answers that are genuinely useful. That is the core insight behind RAG, and working through it hands-on made it stick in a way that reading about it alone would not have.

I also learned that AI features are only as trustworthy as the system around them. The scheduling logic, the conflict detection, the structured knowledge base — all of that deterministic scaffolding is what makes it safe to use the AI's output. Without it, you are just trusting a language model to get pet care right, which is not a comfortable position. The human review step at the end of the flow is not an afterthought; it is a deliberate acknowledgment that the AI can make mistakes and the owner should have final say.

Finally, working within the free-tier constraint forced me to think about cost and efficiency early. Using a hand-curated knowledge base instead of embeddings, a small fast model instead of a large slow one, and a focused retrieval strategy instead of full-text search — these are the kinds of pragmatic trade-offs that matter in real projects, and I am glad the constraint pushed me toward them.

---

## Project Structure

```
applied-ai-system-project/
├── app.py               # Streamlit UI
├── pawpal_system.py     # Core logic: Pet, Task, Owner, Scheduler, PetCareRAG, PawPalAI
├── main.py              # CLI demo / quick test runner
├── requirements.txt
├── tests/
│   └── test_pawpal.py   # 22 pytest tests: scheduling logic + RAG retrieval
└── README.md
```

## Final walkthrough
Here is the link to watch the final demo: https://www.loom.com/share/6391cbdf1e17488b893ae7adbcb75b1d