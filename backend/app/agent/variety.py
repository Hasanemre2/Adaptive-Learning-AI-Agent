"""Question variety: the agent, not the model, decides what each question tests.

Left alone, a model writes the same kind of question every round ("Which statement
about X is true?") and keeps testing the same key point. Before questions are
generated, every requested question therefore gets a *slot*:

* a key point of the topic, the least tested ones first, so later rounds reach
  the whole topic;
* a question style (recall, apply, compare, ...), the styles used least for this
  topic first, matched to the planned difficulty;
* a question type that suits the style, mixed within the quiz.

The model fills the slots. Near-duplicates of earlier questions are recognized by
word overlap (``is_similar``), not only by identical text.
"""

import random
import re
from collections import Counter
from dataclasses import dataclass

QUESTION_TYPES = ("multiple_choice", "true_false", "short_answer")
CHOICE_TYPES = ("multiple_choice", "true_false")  # graded in code, without the LLM

# style -> (what the question does, types that suit it, most suitable first)
STYLES: dict[str, tuple[str, tuple[str, ...]]] = {
    "recall": ("recognize a definition, term or fact stated in the text", ("multiple_choice", "true_false")),
    "explain": ("explain why or how something happens, in the student's own words", ("short_answer", "multiple_choice")),
    "apply": ("apply the idea to a new, concrete example or situation", ("multiple_choice", "short_answer")),
    "compare": ("compare or contrast two related concepts from the text", ("short_answer", "multiple_choice")),
    "cause_effect": ("predict the consequence of a change, or find the cause of an outcome", ("multiple_choice", "short_answer")),
    "misconception": ("judge a plausible but possibly wrong claim (a common misconception)", ("true_false", "multiple_choice")),
    "process": ("order the steps of a process or say which step does what", ("multiple_choice", "short_answer")),
}

STYLES_BY_DIFFICULTY: dict[str, tuple[str, ...]] = {
    "easy": ("recall", "misconception", "explain", "process"),
    "medium": ("explain", "apply", "process", "compare", "misconception", "cause_effect"),
    "hard": ("apply", "cause_effect", "compare", "misconception"),
}


@dataclass(frozen=True)
class QuestionSlot:
    number: int  # 1-based within the topic block
    type: str
    style: str
    key_point: int | None  # 1-based index into the topic's key points

    def render(self, key_points: list[str]) -> str:
        what = STYLES[self.style][0]
        line = f"- Q{self.number}: type={self.type}, style={self.style} ({what})"
        if self.key_point is not None and self.key_point <= len(key_points):
            line += f"; test key point {self.key_point}: \"{key_points[self.key_point - 1]}\""
        return line


@dataclass(frozen=True)
class PastQuestion:
    """What an earlier question of the same topic tested."""

    text: str
    type: str
    style: str
    key_point: int | None


def plan_slots(
    count: int, difficulty: str, num_key_points: int, history: list[PastQuestion], rng: random.Random
) -> list[QuestionSlot]:
    """Choose type, style and key point for ``count`` new questions of one topic."""
    key_uses = Counter(p.key_point for p in history if p.key_point)
    style_uses = Counter(p.style for p in history if p.style)

    # Key points: least tested first; ties broken at random so rounds differ.
    order = list(range(1, num_key_points + 1))
    rng.shuffle(order)
    order.sort(key=lambda k: key_uses[k])

    styles = list(STYLES_BY_DIFFICULTY.get(difficulty, STYLES_BY_DIFFICULTY["medium"]))
    rng.shuffle(styles)
    styles.sort(key=lambda s: style_uses[s])

    slots, used_types = [], Counter()
    for i in range(count):
        style = styles[i % len(styles)]
        suited = STYLES[style][1]
        # The suited type used least in this topic block; the most suitable one wins ties.
        kind = min(suited, key=lambda t: (used_types[t], suited.index(t)))
        used_types[kind] += 1
        key_point = order[i % len(order)] if order else None
        slots.append(QuestionSlot(i + 1, kind, style, key_point))
    return slots


_STOPWORDS = {
    "the", "and", "for", "are", "was", "were", "which", "what", "that", "this", "with", "from", "does", "how",
    "why", "its", "their", "about", "into", "than", "then", "when", "following", "statement", "true", "false",
    "document", "according", "text", "describe", "explain", "best", "most", "aşağıdakilerden", "hangisi",
    "nedir", "neden", "nasıl", "için", "ile", "bir", "olarak", "göre", "doğru", "yanlış", "metne",
}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 2 and w not in _STOPWORDS and not w.isdigit()}


def is_similar(a: str, b: str, threshold: float = 0.7) -> bool:
    """True if two questions ask nearly the same thing (word overlap, Jaccard)."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return a.strip().lower() == b.strip().lower()
    return len(wa & wb) / len(wa | wb) >= threshold
