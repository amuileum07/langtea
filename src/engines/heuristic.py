"""Zero-weight offline heuristic engine for instant onboarding, demos, and testing.

Matches FSI-grade English collocations/idiomatic frames present in or thematically close
to the input text, returning 100% pre-vetted, copyright-free synthesized drills.
"""

from __future__ import annotations

import re

import numpy as np

from src.schemas import ChunkItem

_CURATED_BANK: tuple[tuple[tuple[str, ...], ChunkItem], ...] = (
    (
        ("sidetrack", "sidetracked", "distract", "focus", "attention", "notification"),
        ChunkItem(
            chunk="get sidetracked",
            meaning="to lose focus on the main task and start doing something less important",
            meaning_ko="곁길로 새다, 본래 하던 일에서 주의가 흐트러지다",
            example="It is easy to get sidetracked when message alerts keep popping up.",
            drill_past="I got sidetracked for twenty minutes while organizing my desk.",
            drill_question="What usually makes you get sidetracked when working on a long project?",
        ),
    ),
    (
        ("carve", "schedule", "morning", "routine", "habit", "busy", "time"),
        ChunkItem(
            chunk="carve out time",
            meaning="to intentionally set aside time for an activity despite a busy schedule",
            meaning_ko="바쁜 일정 속에서 일부러 시간을 따로 내다",
            example="Even during a hectic week, try to carve out time for quiet reading.",
            drill_past="She carved out thirty minutes before breakfast to review her notes.",
            drill_question="How do you carve out time for exercise when your calendar is full?",
        ),
    ),
    (
        ("narrow", "option", "choice", "decide", "list", "priority"),
        ChunkItem(
            chunk="narrow down the options",
            meaning="to reduce a large number of possibilities to a smaller, manageable set",
            meaning_ko="선택지를 좁히다, 후보를 추려내다",
            example="Let us narrow down the options to two realistic plans before Friday.",
            drill_past="We narrowed down the options after comparing the maintenance costs.",
            drill_question="What criteria help you narrow down the options when buying new gear?",
        ),
    ),
    (
        ("boil", "essence", "core", "summary", "main", "point", "simple"),
        ChunkItem(
            chunk="boil down to",
            meaning="to have something as the single most basic or essential factor",
            meaning_ko="결국 ~로 귀결되다, 핵심을 요약하면 ~이다",
            example="Consistent progress often boils down to steady daily habits.",
            drill_past="The whole debate boiled down to how much budget remained.",
            drill_question="In your view, what does effective language learning boil down to?",
        ),
    ),
    (
        ("keep", "track", "log", "progress", "record", "measure", "note"),
        ChunkItem(
            chunk="keep track of",
            meaning="to stay informed about how something is changing or progressing over time",
            meaning_ko="~을 꾸준히 기록하다, 놓치지 않고 파악하다",
            example="A plain notebook helps me keep track of new phrases I practice.",
            drill_past="He kept track of his weekly speaking hours in a simple table.",
            drill_question="How do you keep track of tasks that span several weeks?",
        ),
    ),
    (
        ("second", "nature", "automatic", "fluent", "practice", "repeat", "drill"),
        ChunkItem(
            chunk="become second nature",
            meaning="to become so familiar through practice that you do it effortlessly",
            meaning_ko="몸에 배다, 의식하지 않아도 자연스럽게 나오다",
            example="With enough spoken repetition, sentence patterns become second nature.",
            drill_past="Checking the checklist before launch quickly became second nature.",
            drill_question="Which daily habit has recently become second nature to you?",
        ),
    ),
    (
        ("step", "back", "perspective", "review", "reflect", "overwhelmed"),
        ChunkItem(
            chunk="take a step back",
            meaning="to pause momentarily in order to evaluate a situation more objectively",
            meaning_ko="한 걸음 물러서서 객관적으로 바라보다",
            example="When a problem feels tangled, it helps to take a step back first.",
            drill_past="I took a step back and rewrote the outline from scratch.",
            drill_question="When was the last time you needed to take a step back from a project?",
        ),
    ),
    (
        ("off", "ground", "start", "launch", "begin", "project", "idea"),
        ChunkItem(
            chunk="get off the ground",
            meaning="to start happening or making real progress successfully",
            meaning_ko="(계획·프로젝트가) 본격적으로 궤도에 오르다, 시작되다",
            example="A lightweight prototype helps a new idea get off the ground quickly.",
            drill_past="Their study group finally got off the ground in early autumn.",
            drill_question="What does a side project need most to get off the ground?",
        ),
    ),
    (
        ("on", "same", "page", "align", "team", "agree", "communicate"),
        ChunkItem(
            chunk="stay on the same page",
            meaning="to maintain shared understanding and agreement within a group",
            meaning_ko="이해관계를 일치시키다, 같은 방향을 공유하다",
            example="Short written summaries help everyone stay on the same page.",
            drill_past="Weekly check-ins helped the team stay on the same page.",
            drill_question="How do you make sure collaborators stay on the same page?",
        ),
    ),
    (
        ("trade", "off", "balance", "speed", "quality", "compromise", "system"),
        ChunkItem(
            chunk="weigh the trade-offs",
            meaning="to carefully compare the advantages and disadvantages of competing choices",
            meaning_ko="장단점(득실)을 저울질하다",
            example="Engineers constantly weigh the trade-offs between speed and memory.",
            drill_past="We weighed the trade-offs before choosing a local-first design.",
            drill_question="How do you weigh the trade-offs between depth and speed when studying?",
        ),
    ),
    (
        ("brush", "up", "review", "skill", "language", "rusty", "learn"),
        ChunkItem(
            chunk="brush up on",
            meaning="to quickly improve knowledge or a skill you have not used for a while",
            meaning_ko="(잊어가던 기술·지식을) 다시 가다듬다, 복습하다",
            example="I want to brush up on spoken transitions before next month's seminar.",
            drill_past="He brushed up on basic statistics over the weekend.",
            drill_question="What topic would you like to brush up on this season?",
        ),
    ),
    (
        ("rule", "thumb", "guide", "estimate", "practical", "general"),
        ChunkItem(
            chunk="as a rule of thumb",
            meaning="as a practical, approximate guideline based on experience",
            meaning_ko="경험상 대략적인 기준으로, 어림잡아 말하자면",
            example="As a rule of thumb, five active chunks per day are plenty to master.",
            drill_past="As a rule of thumb, she left buffer time between afternoon meetings.",
            drill_question="What do you follow as a rule of thumb when planning your day?",
        ),
    ),
)


class HeuristicChunkEngine:
    """Offline thematic chunk matcher used when OpenVINO LLM weights are not yet installed."""

    def extract_chunks(self, text: str, count: int = 5) -> tuple[list[ChunkItem], str]:
        lowered = text.lower()
        tokens = set(re.findall(r"[a-z']+", lowered))

        scored: list[tuple[int, int, ChunkItem]] = []
        for idx, (keywords, item) in enumerate(_CURATED_BANK):
            phrase_hit = 10 if item.chunk.lower() in lowered else 0
            kw_hits = sum(2 for kw in keywords if kw in tokens or kw in lowered)
            scored.append((phrase_hit + kw_hits, -idx, item))

        scored.sort(reverse=True, key=lambda row: (row[0], row[1]))
        selected = [
            ChunkItem(
                chunk=row[2].chunk,
                meaning=row[2].meaning,
                meaning_ko=row[2].meaning_ko,
                example=row[2].example,
                drill_past=row[2].drill_past,
                drill_question=row[2].drill_question,
            )
            for row in scored[: max(1, count)]
        ]
        return selected, "heuristic-offline"


class PlaceholderSpeechEngine:
    """Offline fallback STT engine reporting audio metrics when Whisper IR is not yet downloaded."""

    def transcribe(self, audio_16k: np.ndarray, duration_sec: float) -> tuple[str, str]:
        rms = float(np.sqrt(np.mean(np.square(audio_16k)))) if audio_16k.size else 0.0
        energy_note = "clear voice signal detected" if rms > 0.008 else "very quiet audio signal"
        message = (
            f"[Offline Whisper model not yet downloaded — recorded {duration_sec:.1f}s "
            f"({energy_note}). Run `uv run langtea models --download stt` after "
            f"`uv sync --extra ai` to enable local NPU Whisper transcription.]"
        )
        return message, "stt-placeholder"
