from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

import logging
import os

from google import genai

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("pawpal")


# ── Pet Care Knowledge Base ───────────────────────────────────────────────────
# Structured care facts organized by species and age group.
# PetCareRAG.retrieve() selects the relevant subset before every AI call,
# so Claude's answers are grounded in domain knowledge rather than generic training data.

PET_CARE_KB: dict[str, dict] = {
    "dog": {
        "general": [
            "Dogs need at least 30 minutes of exercise daily to prevent obesity and anxiety.",
            "Fresh water must be available at all times.",
            "Annual vet checkups keep vaccinations current and catch issues early.",
            "Regular brushing (2–3×/week) reduces shedding and helps spot skin problems.",
            "Dental disease is the #1 health problem in dogs — daily brushing is ideal.",
        ],
        "puppy": [
            "Puppies (under 1 year) need socialization with people and other dogs to prevent fearfulness.",
            "Feed puppies 3–4 small meals a day rather than one large one.",
            "Start basic training (sit, stay, come) immediately — keep sessions short and fun.",
            "Puppies sleep up to 18–20 hours a day; adequate rest is critical for growth.",
        ],
        "senior": [
            "Senior dogs (7+ years) benefit from joint supplements like glucosamine and fish oil.",
            "Vet visits every 6 months are recommended for dogs over 7.",
            "Shorter, more frequent walks protect aging joints better than one long outing.",
            "Watch for cognitive dysfunction signs: confusion, changed sleep, house-training lapses.",
        ],
        "default_tasks": ["Morning walk", "Feeding", "Evening walk", "Dental brushing", "Grooming session", "Vet checkup"],
    },
    "cat": {
        "general": [
            "Cats are obligate carnivores — diet must be high in animal protein.",
            "Litter boxes should be scooped daily and fully replaced weekly.",
            "10–15 minutes of interactive play daily reduces stress and behavioral issues.",
            "Cats hide illness well; regular vet visits are the best early-detection tool.",
            "Scratching posts protect furniture and keep claws healthy.",
        ],
        "kitten": [
            "Kittens need socialization during the 2–7 week window to grow up confident.",
            "Feed kitten-formula food until 12 months old.",
            "Provide vertical space and scratching surfaces from day one.",
        ],
        "senior": [
            "Senior cats (11+ years) are prone to kidney disease — monitor water intake closely.",
            "Dental disease affects 70% of cats over 3; professional cleaning may be needed.",
            "Schedule vet visits every 6 months for cats over 10.",
        ],
        "default_tasks": ["Feeding", "Litter box cleaning", "Playtime", "Brushing", "Vet checkup"],
    },
    "rabbit": {
        "general": [
            "Unlimited timothy hay should make up 80% of a rabbit's diet.",
            "Fresh leafy greens daily; limit high-sugar fruits to tiny treats.",
            "Rabbits need at least 3 hours of supervised free-roam time outside their enclosure.",
            "Rabbits are social — they do best with a bonded companion or daily human interaction.",
        ],
        "default_tasks": ["Feeding", "Hay refill", "Free-roam time", "Enclosure cleaning", "Vet checkup"],
    },
    "other": {
        "general": [
            "Consult a vet specializing in exotic or small animals for species-specific guidance.",
            "Ensure the habitat has correct temperature, humidity, and lighting for the species.",
            "Provide a species-appropriate diet and daily enrichment.",
        ],
        "default_tasks": ["Feeding", "Habitat cleaning", "Enrichment activity", "Vet checkup"],
    },
}


@dataclass
class Pet:
    name: str
    species: str  # "dog", "cat", "other"
    age: int
    preferences: list[str] = field(default_factory=list)
    tasks: list = field(default_factory=list)

    def add_task(self, task) -> None:
        """Add a Task to this pet's task list."""
        self.tasks.append(task)

    def get_species_defaults(self) -> list[str]:
        """Return default task titles recommended for this species."""
        species_data = PET_CARE_KB.get(self.species, PET_CARE_KB["other"])
        return species_data.get("default_tasks", [])


@dataclass
class Task:
    title: str
    duration_minutes: int
    priority: str  # "low", "medium", "high"
    preferred_time: Optional[str] = None  # "morning", "afternoon", "evening"
    recurrence: Optional[str] = None  # "daily", "weekly", or None
    due_date: Optional[date] = None   # date this task is due
    pet_name: Optional[str] = None    # which pet this task belongs to
    is_complete: bool = False

    def mark_complete(self) -> Optional["Task"]:
        """Mark this task as completed and return a new Task for the next occurrence if recurring.

        Next due date is calculated as:
          - "daily"  → due_date + 1 day
          - "weekly" → due_date + 7 days
        Falls back to today if due_date is not set.
        """
        self.is_complete = True
        if self.recurrence in ("daily", "weekly"):
            base = self.due_date or date.today()
            delta = timedelta(days=1) if self.recurrence == "daily" else timedelta(weeks=1)
            return Task(
                title=self.title,
                duration_minutes=self.duration_minutes,
                priority=self.priority,
                preferred_time=self.preferred_time,
                recurrence=self.recurrence,
                due_date=base + delta,
                pet_name=self.pet_name,
            )
        return None

    def priority_value(self) -> int:
        """Return a numeric weight for sorting: high=3, medium=2, low=1."""
        return {"high": 3, "medium": 2, "low": 1}.get(self.priority, 1)


class Owner:
    def __init__(self, name: str, available_start: int, available_end: int):
        self.name = name
        self.available_start = available_start  # hour, e.g. 8 for 8am
        self.available_end = available_end      # hour, e.g. 20 for 8pm
        self.pets: list[Pet] = []

    def add_pet(self, pet: Pet) -> None:
        """Add a Pet to this owner's list of pets."""
        self.pets.append(pet)


class Scheduler:
    def __init__(self, owner: Owner):
        self.owner = owner
        self.tasks: list[Task] = []
        # Each entry is (task, assigned_start_hour) — populated by build_schedule()
        self._schedule: list[tuple[Task, int]] = []

    def add_task(self, task: Task) -> None:
        """Add a Task to the schedule."""
        self.tasks.append(task)

    def sort_by_time(self) -> list[Task]:
        """Return tasks sorted by preferred_time slot in chronological order.

        Ordering: morning (8) → afternoon (13) → evening (17).
        Tasks with an unrecognized or missing preferred_time default to 12 (midday),
        placing them between morning and afternoon slots.

        Returns:
            A new sorted list; self.tasks is not modified.
        """
        TIME_ORDER = {"morning": 8, "afternoon": 13, "evening": 17}
        return sorted(self.tasks, key=lambda t: TIME_ORDER.get(t.preferred_time, 12))

    def filter_tasks(self, *, is_complete: Optional[bool] = None, pet_name: Optional[str] = None) -> list[Task]:
        """Return tasks filtered by completion status and/or pet name.

        Args:
            is_complete: If True, return only completed tasks. If False, only incomplete. If None, skip this filter.
            pet_name:    If provided, return only tasks belonging to that pet. If None, skip this filter.
        """
        results = self.tasks
        if is_complete is not None:
            results = [t for t in results if t.is_complete == is_complete]
        if pet_name is not None:
            results = [t for t in results if t.pet_name == pet_name]
        return results

    def complete_task(self, task: Task) -> Optional[Task]:
        """Mark a task complete and auto-schedule its next occurrence if recurring.

        Returns the newly created Task, or None if the task is not recurring.
        """
        next_task = task.mark_complete()
        if next_task is not None:
            self.tasks.append(next_task)
        return next_task

    def detect_conflicts(self) -> list[str]:
        """Check self._schedule for overlapping tasks and return a list of warning strings.

        Two tasks conflict when their time windows overlap:
            A.start < B.end  and  B.start < A.end
        Returns an empty list if no conflicts are found.
        """
        warnings = []
        entries = [(task, start, start + task.duration_minutes / 60) for task, start in self._schedule]
        for i in range(len(entries)):
            for j in range(i + 1, len(entries)):
                task_a, start_a, end_a = entries[i]
                task_b, start_b, end_b = entries[j]
                if start_a < end_b and start_b < end_a:
                    warnings.append(
                        f"WARNING: '{task_a.title}' ({task_a.pet_name}, "
                        f"{start_a:.2f}-{end_a:.2f}) overlaps with "
                        f"'{task_b.title}' ({task_b.pet_name}, "
                        f"{start_b:.2f}-{end_b:.2f})"
                    )
        return warnings

    def build_schedule(self) -> list[Task]:
        """Sort and place tasks within the owner's available hours; store results in self._schedule."""
        TIME_ORDER = {"morning": 8, "afternoon": 13, "evening": 17}
        incomplete = [t for t in self.tasks if not t.is_complete]
        sorted_tasks = sorted(
            incomplete,
            key=lambda t: (TIME_ORDER.get(t.preferred_time, 12), -t.priority_value()),
        )
        self._schedule = []
        cursor = float(self.owner.available_start)
        for task in sorted_tasks:
            preferred_hour = TIME_ORDER.get(task.preferred_time, cursor)
            start = max(cursor, preferred_hour, float(self.owner.available_start))
            end = start + task.duration_minutes / 60
            if end <= self.owner.available_end:
                self._schedule.append((task, start))
                cursor = end
        return [task for task, _ in self._schedule]

    def explain_schedule(self) -> str:
        """Return a human-readable summary of scheduled tasks; requires build_schedule() first."""
        if not self._schedule:
            return "No tasks scheduled. Call build_schedule() first."
        lines = [f"{self.owner.name}'s Pet Care Schedule", "=" * 40]
        for task, hour in self._schedule:
            h = int(hour)
            m = int((hour - h) * 60)
            lines.append(
                f"  {h:02d}:{m:02d}  [{task.priority.upper()}] {task.title}"
                f" ({task.pet_name}, {task.duration_minutes} min)"
                + (f"  [repeats {task.recurrence}]" if task.recurrence else "")
            )
        conflicts = self.detect_conflicts()
        if conflicts:
            lines.append("")
            lines.extend(conflicts)
        return "\n".join(lines)


# ── RAG: Retrieval Layer ──────────────────────────────────────────────────────

class PetCareRAG:
    """
    Retrieval layer for RAG (Retrieval-Augmented Generation).

    Before every AI call, retrieve() pulls the relevant subset of PET_CARE_KB
    for the given pet — general species facts plus age-group-specific facts.
    These facts are injected into the Claude prompt so answers are grounded in
    domain knowledge rather than relying on general training data alone.
    """

    def __init__(self, kb: dict = PET_CARE_KB):
        self.kb = kb

    def retrieve(self, pet: "Pet") -> list[str]:
        """Return relevant care facts for this pet based on species and age."""
        species_data = self.kb.get(pet.species, self.kb["other"])
        facts: list[str] = list(species_data.get("general", []))

        # Layer in age-group facts on top of general ones
        if pet.species == "dog":
            age_key = "puppy" if pet.age < 1 else ("senior" if pet.age >= 7 else None)
        elif pet.species == "cat":
            age_key = "kitten" if pet.age < 1 else ("senior" if pet.age >= 11 else None)
        else:
            age_key = None

        if age_key:
            facts.extend(species_data.get(age_key, []))

        # Deduplicate while preserving insertion order
        seen: set[str] = set()
        unique: list[str] = []
        for f in facts:
            if f not in seen:
                seen.add(f)
                unique.append(f)
        return unique


# ── AI Layer ──────────────────────────────────────────────────────────────────

class PawPalAI:
    """
    RAG-powered AI features for PawPal.

    Every method follows the same pattern:
      1. retrieve() — pull relevant care facts from PET_CARE_KB via PetCareRAG
      2. inject  — embed those facts into the Gemini prompt as context
      3. generate — Gemini formulates its response using the retrieved facts,
                    not just its general training data
    """

    def __init__(self, scheduler: "Scheduler", model: str = "gemini-2.0-flash"):
        self.scheduler = scheduler
        self.rag = PetCareRAG()
        self._client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY", ""))
        self._model_name = model

    def retrieve_for_pet(self, pet: "Pet") -> list[str]:
        """Public helper — returns the facts that would be retrieved for this pet."""
        return self.rag.retrieve(pet)

    def explain_schedule_ai(self) -> str:
        """
        Generate a personalized, expert explanation of the current schedule.

        RAG flow:
          - retrieve() fetches species + age-specific care facts for every pet
          - Those facts are injected into the prompt as context
          - Claude explains WHY each task matters, citing the retrieved facts
        """
        if not self.scheduler._schedule:
            return "No schedule found. Run 'Generate schedule' first."

        # Step 1 — Retrieve relevant facts for all pets in the schedule (RAG)
        all_facts: list[str] = []
        for pet in self.scheduler.owner.pets:
            facts = self.rag.retrieve(pet)
            logger.info("RAG retrieve: pet=%s species=%s age=%d → %d facts returned",
                        pet.name, pet.species, pet.age, len(facts))
            all_facts.extend(f"[{pet.name} – {pet.species}] {f}" for f in facts)

        context = "\n".join(f"• {f}" for f in all_facts)

        # Step 2 — Build schedule summary string
        schedule_lines = []
        for task, hour in self.scheduler._schedule:
            h, m = int(hour), int((hour % 1) * 60)
            schedule_lines.append(
                f"  {h:02d}:{m:02d} — {task.title} for {task.pet_name} "
                f"({task.duration_minutes} min, {task.priority} priority"
                + (f", repeats {task.recurrence}" if task.recurrence else "") + ")"
            )
        schedule_str = "\n".join(schedule_lines)

        # Step 3 — Ask Gemini to explain the schedule using the retrieved facts
        prompt = f"""You are a friendly, expert pet care advisor.

Explain the following care schedule to the owner in 4–6 sentences.
Use the retrieved care facts below to explain WHY each task matters for their specific pet.
Be warm, encouraging, and practical.

Today's schedule:
{schedule_str}

Retrieved care knowledge (use this to ground your explanation):
{context}

Write in plain English — no bullet points, no headers."""

        try:
            logger.info("Calling Gemini model=%s prompt_length=%d chars",
                        self._model_name, len(prompt))
            response = self._client.models.generate_content(
                model=self._model_name,
                contents=prompt,
            )
            logger.info("Gemini response received, length=%d chars", len(response.text))
            return response.text.strip()
        except Exception as e:
            logger.error("Gemini API call failed: %s", e)
            return f"AI explanation unavailable — API error: {e}"
