"""Difficulty/pace-based curriculum scheduler and local completion tracker."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from src.schemas import (
    DEFAULT_CURRICULUM_DECK,
    SURVIVAL_CURRICULUM_DECK,
    USER_NOTES_DECK,
    WORK_CURRICULUM_DECK,
    ChunkDocument,
)

DECK_METADATA: dict[str, dict[str, str]] = {
    DEFAULT_CURRICULUM_DECK: {
        "id": DEFAULT_CURRICULUM_DECK,
        "name": "기본 일상회화",
        "description": "4주(28상황) · 매일 쓰는 핵심 표현 196개와 실전 대화문",
    },
    SURVIVAL_CURRICULUM_DECK: {
        "id": SURVIVAL_CURRICULUM_DECK,
        "name": "긴급·트러블슈팅",
        "description": "2주(14상황) · 수하물 분실·병원·환불·항의·협상 등 고압박 상황 98개",
    },
    WORK_CURRICULUM_DECK: {
        "id": WORK_CURRICULUM_DECK,
        "name": "대학·실무 토론",
        "description": "2주(14상황) · 발표·Q&A·반박·코드리뷰·면접·협업 표현 98개",
    },
    USER_NOTES_DECK: {
        "id": USER_NOTES_DECK,
        "name": "내 추출 노트",
        "description": "직접 읽거나 들은 자료에서 추출해 추가한 표현 노트",
    },
}

DIFFICULTY_PRESETS: dict[str, dict[str, object]] = {
    "easy": {
        "id": "easy",
        "label": "입문 · 여유 (하루 3개)",
        "daily_chunks": 3,
        "note": "천천히 익히는 10주(66일) 과정",
    },
    "light": {
        "id": "light",
        "label": "초급 · 완만 (하루 5개)",
        "daily_chunks": 5,
        "note": "부담을 낮춘 6주(40일) 과정",
    },
    "standard": {
        "id": "standard",
        "label": "표준 · 기본 (하루 7개 · 상황 1개)",
        "daily_chunks": 7,
        "note": "기본 4주(28일) 일상회화 완성 코스",
    },
    "intensive": {
        "id": "intensive",
        "label": "중급 · 집중 (하루 10개)",
        "daily_chunks": 10,
        "note": "3주(20일) 안에 빠르게 1회독",
    },
    "fast": {
        "id": "fast",
        "label": "고급 · 단기 (하루 14개 · 상황 2개)",
        "daily_chunks": 14,
        "note": "하루 두 상황씩 2주(14일) 완성",
    },
    "sprint": {
        "id": "sprint",
        "label": "복습 · 압축 (하루 28개 · 상황 4개)",
        "daily_chunks": 28,
        "note": "아는 표현 점검용 1주(7일) 압축 과정",
    },
}


@dataclass(slots=True)
class ProgressState:
    """User's local study preferences and learned chunk keys (stored in `private/`)."""

    difficulty: str = "standard"
    custom_daily_chunks: int = 7
    learned_chunks: set[str] | None = None

    def resolved_daily_chunks(self) -> int:
        if self.difficulty == "custom":
            return max(1, min(40, self.custom_daily_chunks))
        preset = DIFFICULTY_PRESETS.get(self.difficulty, DIFFICULTY_PRESETS["standard"])
        return int(preset["daily_chunks"])  # type: ignore[call-overload]


def load_progress_state(progress_path: Path) -> ProgressState:
    if not progress_path.is_file():
        return ProgressState(learned_chunks=set())
    try:
        raw = json.loads(progress_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ProgressState(learned_chunks=set())
    if not isinstance(raw, dict):
        return ProgressState(learned_chunks=set())
    learned = {str(x).strip().lower() for x in (raw.get("learned_chunks") or []) if str(x).strip()}
    return ProgressState(
        difficulty=str(raw.get("difficulty") or "standard"),
        custom_daily_chunks=max(1, min(40, int(raw.get("custom_daily_chunks") or 5))),
        learned_chunks=learned,
    )


def save_progress_state(progress_path: Path, state: ProgressState) -> None:
    progress_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "difficulty": state.difficulty,
        "custom_daily_chunks": state.custom_daily_chunks,
        "learned_chunks": sorted(state.learned_chunks or set()),
    }
    progress_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def build_paced_curriculum(
    docs: list[ChunkDocument],
    *,
    daily_chunks: int,
    learned_chunks: set[str] | None = None,
) -> dict[str, object]:
    """Slice a curriculum deck into dynamic N-week / M-day sessions based on daily chunk count."""
    per_day = max(1, min(40, daily_chunks))
    learned = learned_chunks or set()

    ordered_docs = sorted(
        docs,
        key=lambda d: (d.week, d.day if d.day is not None else 999, d.date, d.topic),
    )

    flat_entries: list[tuple[str, list[str], dict[str, str]]] = []
    for doc in ordered_docs:
        clean_topic = doc.topic
        for item in doc.chunks:
            flat_entries.append((clean_topic, doc.tags, item.to_dict()))

    total_chunks = len(flat_entries)
    total_days = math.ceil(total_chunks / per_day) if total_chunks > 0 else 0
    total_weeks = math.ceil(total_days / 7) if total_days > 0 else 0

    sessions: list[dict[str, object]] = []
    completed_days = 0
    for day_idx in range(total_days):
        day_no = day_idx + 1
        week_no = (day_idx // 7) + 1
        day_in_week = (day_idx % 7) + 1
        batch = flat_entries[day_idx * per_day : (day_idx + 1) * per_day]

        topics_seen: list[str] = []
        tags_seen: list[str] = []
        chunk_dicts: list[dict[str, str]] = []
        for topic_str, tag_list, chunk_dict in batch:
            if topic_str not in topics_seen:
                topics_seen.append(topic_str)
            for t in tag_list:
                if t not in tags_seen:
                    tags_seen.append(t)
            chunk_dicts.append(chunk_dict)

        combined_title = " · ".join(topics_seen[:2])
        if len(topics_seen) > 2:
            combined_title += f" 외 {len(topics_seen) - 2}"

        day_learned_count = sum(1 for c in chunk_dicts if c["chunk"].strip().lower() in learned)
        is_completed = len(chunk_dicts) > 0 and day_learned_count == len(chunk_dicts)
        if is_completed:
            completed_days += 1

        sessions.append(
            {
                "day_no": day_no,
                "week_no": week_no,
                "day_in_week": day_in_week,
                "title": combined_title,
                "tags": tags_seen[:4],
                "chunk_count": len(chunk_dicts),
                "learned_count": day_learned_count,
                "completed": is_completed,
                "chunks": chunk_dicts,
            }
        )

    total_learned = sum(1 for _, _, c in flat_entries if c["chunk"].strip().lower() in learned)
    return {
        "daily_chunks": per_day,
        "total_chunks": total_chunks,
        "learned_chunks": total_learned,
        "total_days": total_days,
        "completed_days": completed_days,
        "total_weeks": total_weeks,
        "presets": list(DIFFICULTY_PRESETS.values()),
        "sessions": sessions,
    }
