"""Offline stand-in for a real LLM (LLM_PROVIDER=mock).

It builds answers from the task inputs with simple text heuristics, so the whole
app can be run, demoed and tested without an API key. The quality is basic on
purpose: questions are made from sentences of the document, grading is word
overlap. Switch to a real provider in backend/.env for meaningful results.
"""

import re

from pydantic import BaseModel

from app.llm.base import LLMError, LLMProvider, LLMRequest

GENERIC_DISTRACTORS = [
    "The document says this only applies in rare exceptional cases.",
    "The document presents this as an outdated idea that is no longer used.",
    "The document does not connect this idea to the topic at all.",
]


def _sentences(text: str) -> list[str]:
    lines = text.strip().splitlines()
    if len(lines) > 1 and len(lines[0]) < 60 and not lines[0].rstrip().endswith("."):
        text = "\n".join(lines[1:])  # drop a heading line so it does not glue onto the first sentence
    parts = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text))
    return [p.strip() for p in parts if 40 <= len(p.strip()) <= 240 and len(p.split()) >= 6]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 3}


def _language(text: str) -> str:
    return "tr" if sum(text.count(c) for c in "ğşıİĞŞ") / max(1, len(text)) > 0.003 else "en"


class MockProvider(LLMProvider):
    name = "mock"
    model = "offline-heuristics"

    def generate(self, request: LLMRequest) -> BaseModel:
        handler = getattr(self, f"_{request.task}", None)
        if handler is None:
            raise LLMError(f"The mock provider cannot handle task '{request.task}'.")
        return request.schema.model_validate(handler(request.inputs))

    # -- tasks -----------------------------------------------------------------

    def _transcribe_pages(self, inputs: dict) -> dict:
        raise LLMError("the offline mock model cannot read images; connect a real model in backend/.env")

    def _analyze_part(self, inputs: dict) -> dict:
        result = self._analyze_document(inputs)
        return {k: result[k] for k in ("summary", "topics")}

    def _merge_topics(self, inputs: dict) -> dict:
        candidates, limit = inputs["candidates"], inputs["max_topics"]
        size = -(-len(candidates) // limit)
        groups = [candidates[i : i + size] for i in range(0, len(candidates), size)]
        return {
            "language": _language(" ".join(inputs["summaries"])), "document_type": "study material", "summary": inputs["summaries"][0],
            "topics": [
                {"name": g[0]["name"], "description": g[0]["description"], "key_points": g[0]["key_points"],
                 "importance": 2, "candidate_ids": [c["id"] for c in g]}
                for g in groups
            ],
        }

    def _analyze_document(self, inputs: dict) -> dict:
        groups: list[tuple[str, list[int]]] = []
        for section in inputs["sections"]:
            name = self._topic_name(section)
            if groups and groups[-1][0] == name:
                groups[-1][1].append(section["id"])
            else:
                groups.append((name, [section["id"]]))

        max_topics = inputs["max_topics"]
        if len(groups) > max_topics:  # merge neighbours into max_topics buckets
            size = -(-len(groups) // max_topics)
            groups = [
                (groups[i][0], [sid for _, ids in groups[i : i + size] for sid in ids])
                for i in range(0, len(groups), size)
            ]

        full_text = " ".join(s["text"] for s in inputs["sections"])
        return {
            "language": _language(full_text),
            "document_type": "study material",
            "summary": " ".join(_sentences(full_text)[:2]) or f"Study material: {inputs['filename']}.",
            "topics": [
                {"name": name, "description": f"Content about {name}.", "section_ids": ids, "importance": 2,
                 "key_points": _sentences(" ".join(s["text"] for s in inputs["sections"] if s["id"] in ids))[:4]}
                for name, ids in groups
            ],
        }

    @staticmethod
    def _topic_name(section: dict) -> str:
        for separator in (" - ", ": "):
            if separator in section["label"]:
                return section["label"].split(separator, 1)[1].strip()
        first_line = section["text"].strip().splitlines()[0]
        return " ".join(first_line.split()[:6]).rstrip(".:,;")

    def _generate_questions(self, inputs: dict) -> dict:
        """One question per slot, phrased by the slot's style and built from the slot's key point."""
        tr = inputs["language"] == "tr"
        all_sentences = {
            t["topic_id"]: _sentences(" ".join(e["text"] for e in t["excerpts"])) for t in inputs["topics"]
        }
        questions = []
        for topic in inputs["topics"]:
            own = topic["key_points"] or all_sentences[topic["topic_id"]] or [f"{topic['name']} is explained in the document."]
            others = [s for tid, sents in all_sentences.items() if tid != topic["topic_id"] for s in sents]
            others += GENERIC_DISTRACTORS
            section_ids = [topic["excerpts"][0]["id"]] if topic["excerpts"] else []
            asked = len(topic["history"]) + len(inputs["asked"])
            for slot in topic["slots"]:
                index = (slot["key_point"] or slot["number"] + asked) - 1
                sentence = own[index % len(own)]
                base = {"topic_id": topic["topic_id"], "slot": slot["number"], "difficulty": topic["difficulty"],
                        "explanation": f"The document states: {sentence}", "section_ids": section_ids}
                questions.append(base | self._question(slot, topic["name"], sentence, others, asked, tr))
        return {"questions": questions}

    @staticmethod
    def _question(slot: dict, name: str, sentence: str, others: list[str], seed: int, tr: bool) -> dict:
        style, kind = slot["style"], slot["type"]
        words = [w for w in re.findall(r"\w+", sentence) if len(w) > 5]
        if kind == "true_false":
            # Every other claim is made false by swapping its longest word for one from another topic.
            pool = [w for o in others for w in re.findall(r"\w+", o) if len(w) > 5]
            swap = sentence
            if seed % 2 and words and pool:
                target = max(words, key=len)
                swap = re.sub(rf"\b{re.escape(target)}\b", pool[seed % len(pool)], sentence, count=1)
            labels = ["Doğru", "Yanlış"] if tr else ["True", "False"]
            prefix = "Doğru mu yanlış mı" if tr else "True or false"
            return {"type": kind, "question": f"{prefix}: {swap}", "options": labels,
                    "correct_option": 0 if swap == sentence else 1, "reference_answer": labels[0 if swap == sentence else 1]}
        if kind == "short_answer":
            stems = {
                "explain": f"Explain in your own words what the document says about {name}, starting from: "
                           f"\"{' '.join(sentence.split()[:7])} ...\"",
                "compare": f"How does this idea from {name} differ from related ideas in the document: "
                           f"\"{' '.join(sentence.split()[:7])} ...\"?",
                "apply": f"Give a concrete example of this idea from {name}: \"{' '.join(sentence.split()[:7])} ...\"",
                "cause_effect": f"What follows from this statement about {name}? \"{' '.join(sentence.split()[:7])} ...\"",
                "process": f"Describe the steps behind this part of {name}: \"{' '.join(sentence.split()[:7])} ...\"",
            }
            question = stems.get(style, stems["explain"])
            return {"type": kind, "question": question, "options": [], "correct_option": None,
                    "reference_answer": sentence}
        if style in ("recall", "process") and words:
            # Fill in the blank: the missing word among words from other sentences.
            answer = sorted(words, key=len, reverse=True)[seed % min(3, len(words))]
            pool = [w for s in others for w in re.findall(r"\w+", s) if len(w) > 5 and w.lower() != answer.lower()]
            distractors = list(dict.fromkeys(pool))[seed % max(1, len(pool) - 3):][:3] or ["energy", "structure", "pressure"]
            options = [answer, *distractors][:4]
            blank = re.sub(rf"\b{re.escape(answer)}\b", "_____", sentence, count=1)
            return {"type": kind, "question": f"Which word completes the statement about {name}? \"{blank}\"",
                    "options": options, "correct_option": 0, "reference_answer": answer}
        hint = " ".join(sorted(words, key=len, reverse=True)[:2])
        name = f"{name} ({hint})" if hint else name
        stems = {
            "misconception": f"A classmate is unsure about {name}. Which claim is actually backed by the document?",
            "apply": f"You are explaining {name} to a friend. Which statement would be correct to use?",
            "cause_effect": f"Which of these describes a real relation in {name}, according to the notes?",
            "compare": f"Which statement belongs to {name} rather than to another topic?",
            "explain": f"Which explanation of {name} matches the document?",
        }
        distractors = [o for o in others if o != sentence][seed % 3:][:3]
        return {"type": kind, "question": stems.get(style, stems["explain"]), "options": [sentence, *distractors],
                "correct_option": 0, "reference_answer": sentence}

    def _evaluate_answers(self, inputs: dict) -> dict:
        evaluations = []
        for item in inputs["items"]:
            expected = _words(item["reference_answer"])
            given = _words(item["student_answer"])
            covered = len(expected & given) / max(1, len(expected))
            score = round(min(1.0, covered * 1.5), 1)
            evaluations.append({
                "question_id": item["question_id"],
                "score": score,
                "feedback": "Good, your answer covers the key points." if score >= 0.8
                else f"Your answer is missing part of the key idea. Expected: {item['reference_answer']}",
                "missing_points": [] if score >= 0.8 else [item["reference_answer"]],
            })
        return {"evaluations": evaluations}

    def _plan_reassessment(self, inputs: dict) -> dict:
        threshold = inputs["threshold"]
        ranked = sorted(inputs["topics"], key=lambda t: 0.5 if t["mastery"] is None else t["mastery"])
        weak = [t for t in ranked if t["mastery"] is None or t["mastery"] < threshold] or ranked
        budget, focus = inputs["num_questions"], []
        for topic in weak:
            if budget <= 0:
                break
            count = min(inputs["max_per_topic"], budget)
            mastery = 0.5 if topic["mastery"] is None else topic["mastery"]
            difficulty = "easy" if mastery < 0.4 else "medium" if mastery < 0.7 else "hard"
            focus.append({"topic_id": topic["topic_id"], "num_questions": count, "difficulty": difficulty,
                          "reason": "Below the mastery goal." if mastery < threshold else "Review."})
            budget -= count
        return {"focus": focus, "strategy": "Focusing on the topics with the lowest mastery."}

    def _recommend_revision(self, inputs: dict) -> dict:
        return {
            "recommendations": [
                {
                    "topic_id": t["topic_id"],
                    "diagnosis": f"Some key ideas of \"{t['name']}\" were missed or mixed up.",
                    "section_ids": [e["id"] for e in t["excerpts"]][:2],
                    "study_tips": [
                        "Re-read the listed sections and summarize each in two sentences.",
                        "Write down the definitions you missed and check them against the text.",
                    ],
                }
                for t in inputs["topics"]
            ],
            "overall_feedback": "Nice work so far. Review the weak topics below, then take the next quiz."
            if inputs["topics"] else "Excellent, every topic in this quiz met the goal.",
        }
