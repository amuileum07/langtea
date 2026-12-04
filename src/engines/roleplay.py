"""Real-time CIA/FSI-style local Roleplay Immersion engine.

Combines the shared local OpenVINO LLM (`Qwen3-4B`) with inflection-aware mission
chunk tracking, configurable pressure levels, instant turn coaching, and strictly
private session archival (`private/roleplays/`).
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date as dt_date
from pathlib import Path

from src.engines.openvino_llm import OpenVinoChunkEngine
from src.schemas import ChunkItem, slugify

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_JSON_OBJ_RE = re.compile(r"\{.*\}", re.DOTALL)
_WORD_RE = re.compile(r"[a-z']+")

_PRONOUN_WILDCARDS: frozenset[str] = frozenset(
    {
        "i",
        "me",
        "my",
        "you",
        "your",
        "he",
        "him",
        "his",
        "she",
        "her",
        "we",
        "us",
        "our",
        "it",
        "this",
        "that",
        "them",
        "their",
        "those",
    }
)

_IRREGULAR_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"get", "gets", "got", "gotten", "getting"}),
    frozenset({"keep", "keeps", "kept", "keeping"}),
    frozenset({"run", "runs", "ran", "running"}),
    frozenset({"sleep", "sleeps", "slept", "sleeping"}),
    frozenset({"take", "takes", "took", "taken", "taking"}),
    frozenset({"make", "makes", "made", "making"}),
    frozenset({"give", "gives", "gave", "given", "giving"}),
    frozenset({"go", "goes", "went", "gone", "going"}),
    frozenset({"have", "has", "had", "having"}),
    frozenset({"be", "am", "is", "are", "was", "were", "been", "being"}),
    frozenset({"say", "says", "said", "saying"}),
    frozenset({"tell", "tells", "told", "telling"}),
    frozenset({"pay", "pays", "paid", "paying"}),
    frozenset({"put", "puts", "putting"}),
    frozenset({"cut", "cuts", "cutting"}),
    frozenset({"hit", "hits", "hitting"}),
    frozenset({"find", "finds", "found", "finding"}),
    frozenset({"come", "comes", "came", "coming"}),
    frozenset({"leave", "leaves", "left", "leaving"}),
    frozenset({"speak", "speaks", "spoke", "spoken", "speaking"}),
    frozenset({"catch", "catches", "caught", "catching"}),
    frozenset({"hold", "holds", "held", "holding"}),
    frozenset({"fall", "falls", "fell", "fallen", "falling"}),
    frozenset({"bring", "brings", "brought", "bringing"}),
    frozenset({"feel", "feels", "felt", "feeling"}),
    frozenset({"throw", "throws", "threw", "thrown", "throwing"}),
    frozenset({"buy", "buys", "bought", "buying"}),
    frozenset({"see", "sees", "saw", "seen", "seeing"}),
    frozenset({"stick", "sticks", "stuck", "sticking"}),
    frozenset({"lose", "loses", "lost", "losing"}),
    frozenset({"freeze", "freezes", "froze", "frozen", "freezing"}),
    frozenset({"draw", "draws", "drew", "drawn", "drawing"}),
    frozenset({"think", "thinks", "thought", "thinking"}),
    frozenset({"stand", "stands", "stood", "standing"}),
    frozenset({"break", "breaks", "broke", "broken", "breaking"}),
    frozenset({"build", "builds", "built", "building"}),
    frozenset({"send", "sends", "sent", "sending"}),
    frozenset({"meet", "meets", "met", "meeting"}),
    frozenset({"wear", "wears", "wore", "worn", "wearing"}),
    frozenset({"grow", "grows", "grew", "grown", "growing"}),
)

_IRREGULAR_MAP: dict[str, frozenset[str]] = {
    word: group for group in _IRREGULAR_GROUPS for word in group
}

PRESSURE_PROFILES: dict[str, dict[str, object]] = {
    "friendly": {
        "id": "friendly",
        "label": "친절 · 워밍업",
        "speed": 0.92,
        "instruction": (
            "Be a warm, cooperative native speaker. Keep sentences clear and natural, "
            "and gently guide the conversation forward."
        ),
    },
    "realistic": {
        "id": "realistic",
        "label": "실전 · 일상 압박",
        "speed": 1.0,
        "instruction": (
            "Be a realistic everyday native speaker with normal constraints, mild friction, "
            "and practical follow-up questions."
        ),
    },
    "high_pressure": {
        "id": "high_pressure",
        "label": "고압박 · CIA/FSI 훈련",
        "speed": 1.08,
        "instruction": (
            "Be a hurried, policy-bound, or skeptical native speaker. Politely push back, "
            "raise an unexpected twist or constraint, and force the learner to negotiate clearly."
        ),
    },
}


def _tokens_match(target_tok: str, spoken_tok: str) -> bool:
    if target_tok == spoken_tok:
        return True
    if target_tok in _PRONOUN_WILDCARDS and spoken_tok in _PRONOUN_WILDCARDS:
        return True
    group = _IRREGULAR_MAP.get(target_tok)
    if group and spoken_tok in group:
        return True
    if len(target_tok) >= 3 and (
        spoken_tok.startswith(target_tok)
        or (target_tok.endswith("e") and spoken_tok.startswith(target_tok[:-1]))
    ):
        return len(spoken_tok) <= len(target_tok) + 4
    return False


def chunk_appears_in_speech(chunk: str, speech_text: str) -> bool:
    """Detect whether a chunk was spoken, allowing verb tense/pronoun inflections."""
    target_tokens = _WORD_RE.findall(chunk.lower())
    spoken_tokens = _WORD_RE.findall(speech_text.lower())
    if not target_tokens or not spoken_tokens:
        return False

    # Allow up to 2 intervening words (e.g. "split the dinner bill", "take that right off the bill")
    t_len = len(target_tokens)
    for start in range(len(spoken_tokens)):
        if not _tokens_match(target_tokens[0], spoken_tokens[start]):
            continue
        pos = start + 1
        matched = 1
        while matched < t_len and pos < len(spoken_tokens):
            window_end = min(len(spoken_tokens), pos + 3)
            found_idx = -1
            for cand in range(pos, window_end):
                if _tokens_match(target_tokens[matched], spoken_tokens[cand]):
                    found_idx = cand
                    break
            if found_idx == -1:
                break
            matched += 1
            pos = found_idx + 1
        if matched == t_len:
            return True
    return False


def detect_used_chunks(mission_chunks: list[ChunkItem], combined_user_text: str) -> list[str]:
    """Return list of mission chunk expressions used across the learner's turns."""
    return [
        item.chunk
        for item in mission_chunks
        if chunk_appears_in_speech(item.chunk, combined_user_text)
    ]


@dataclass(slots=True)
class RoleplayTurn:
    role: str  # "npc" | "user"
    text: str
    feedback_ko: str = ""
    better_en: str = ""
    newly_used_chunks: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "role": self.role,
            "text": self.text,
            "feedback_ko": self.feedback_ko,
            "better_en": self.better_en,
            "newly_used_chunks": list(self.newly_used_chunks),
        }


@dataclass(slots=True)
class RoleplaySession:
    session_id: str
    scenario_title: str
    scenario_brief: str
    pressure: str
    max_turns: int
    mission_chunks: list[ChunkItem]
    turns: list[RoleplayTurn] = field(default_factory=list)
    used_chunks: set[str] = field(default_factory=set)
    engine_label: str = "offline"

    @property
    def user_turn_count(self) -> int:
        return sum(1 for t in self.turns if t.role == "user")

    @property
    def is_finished(self) -> bool:
        return self.user_turn_count >= self.max_turns

    def to_dict(self) -> dict[str, object]:
        used_lower = {u.lower() for u in self.used_chunks}
        missions = [
            {
                "chunk": item.chunk,
                "meaning_ko": item.meaning_ko,
                "example": item.example,
                "used": item.chunk.lower() in used_lower,
            }
            for item in self.mission_chunks
        ]
        return {
            "session_id": self.session_id,
            "scenario_title": self.scenario_title,
            "scenario_brief": self.scenario_brief,
            "pressure": self.pressure,
            "recommended_speed": PRESSURE_PROFILES.get(
                self.pressure, PRESSURE_PROFILES["realistic"]
            )["speed"],
            "max_turns": self.max_turns,
            "user_turn_count": self.user_turn_count,
            "is_finished": self.is_finished,
            "engine_label": self.engine_label,
            "used_count": len(self.used_chunks),
            "mission_chunks": missions,
            "turns": [t.to_dict() for t in self.turns],
        }


def _parse_roleplay_json(raw_output: str) -> tuple[str, str, str]:
    """Extract `(reply, feedback_ko, better_en)` safely from local LLM output."""
    cleaned = _THINK_RE.sub("", raw_output).strip()
    match = _JSON_OBJ_RE.search(cleaned)
    if match:
        candidate = re.sub(r",\s*}", "}", match.group(0))
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                reply = str(obj.get("reply") or "").strip()
                fb = str(obj.get("feedback_ko") or "").strip()
                better = str(obj.get("better_en") or "").strip()
                if reply:
                    return reply, fb, better
        except json.JSONDecodeError:
            pass

    # Fallback: treat cleaned text as plain spoken reply
    plain = " ".join(cleaned.replace("```json", "").replace("```", "").split()).strip()
    if not plain:
        plain = "Could you explain that one more time? Let's figure out what we can do."
    return plain[:320], "자연스럽게 이어가고 있어요. 미션 표현도 한 번 섞어 보세요.", ""


class RoleplayManager:
    """Manages active roleplay sessions using shared local OpenVINO LLM or offline fallback."""

    def __init__(self, llm_engine: OpenVinoChunkEngine | None, roleplays_dir: Path) -> None:
        self._llm = llm_engine
        self._roleplays_dir = roleplays_dir
        self._sessions: dict[str, RoleplaySession] = {}

    def get_session(self, session_id: str) -> RoleplaySession:
        session = self._sessions.get(session_id)
        if session is None:
            raise KeyError(f"Roleplay session not found: {session_id}")
        return session

    def start_session(
        self,
        *,
        scenario_title: str,
        scenario_brief: str,
        mission_chunks: list[ChunkItem],
        pressure: str = "realistic",
        max_turns: int = 6,
        use_llm: bool = True,
    ) -> RoleplaySession:
        resolved_pressure = pressure if pressure in PRESSURE_PROFILES else "realistic"
        clamped_turns = max(3, min(10, int(max_turns)))
        sid = uuid.uuid4().hex[:12]

        opener, engine_label = self._generate_opener(
            scenario_title=scenario_title,
            scenario_brief=scenario_brief,
            mission_chunks=mission_chunks,
            pressure=resolved_pressure,
            use_llm=use_llm,
        )
        session = RoleplaySession(
            session_id=sid,
            scenario_title=scenario_title,
            scenario_brief=scenario_brief,
            pressure=resolved_pressure,
            max_turns=clamped_turns,
            mission_chunks=mission_chunks,
            turns=[RoleplayTurn(role="npc", text=opener)],
            engine_label=engine_label,
        )
        self._sessions[sid] = session
        return session

    def submit_user_turn(
        self,
        session_id: str,
        user_text: str,
        *,
        use_llm: bool = True,
    ) -> RoleplaySession:
        session = self.get_session(session_id)
        cleaned = " ".join(user_text.split()).strip()
        if not cleaned:
            raise ValueError("Spoken reply cannot be empty.")

        before = set(session.used_chunks)
        detected = detect_used_chunks(session.mission_chunks, cleaned)
        newly_used = [c for c in detected if c not in before]
        session.used_chunks.update(detected)

        is_final = (session.user_turn_count + 1) >= session.max_turns
        reply, feedback_ko, better_en, engine_label = self._generate_turn_response(
            session=session,
            user_text=cleaned,
            is_final=is_final,
            use_llm=use_llm,
        )
        session.engine_label = engine_label

        session.turns.append(
            RoleplayTurn(
                role="user",
                text=cleaned,
                feedback_ko=feedback_ko,
                better_en=better_en,
                newly_used_chunks=newly_used,
            )
        )
        session.turns.append(RoleplayTurn(role="npc", text=reply))
        return session

    def save_private_log(self, session_id: str) -> Path:
        """Archive the completed roleplay strictly inside git-ignored `private/roleplays/`."""
        session = self.get_session(session_id)
        self._roleplays_dir.mkdir(parents=True, exist_ok=True)
        today = dt_date.today().isoformat()
        slug = slugify(session.scenario_title, fallback="roleplay")
        target = self._roleplays_dir / f"{today}_{slug}_{session.session_id[:6]}.md"

        used_list = sorted(session.used_chunks)
        missed_list = [
            c.chunk for c in session.mission_chunks if c.chunk not in session.used_chunks
        ]
        lines = [
            "---",
            f'date: "{today}"',
            f'scenario: "{session.scenario_title}"',
            f'pressure: "{session.pressure}"',
            'visibility: "private"',
            f"used_mission_chunks: {len(used_list)}/{len(session.mission_chunks)}",
            "---",
            "",
            f"# Roleplay Log: {session.scenario_title}",
            f"- **Used chunks:** {', '.join(used_list) or '(none)'}",
            f"- **Missed chunks:** {', '.join(missed_list) or '(none)'}",
            "",
            "## Transcript & Instant Coaching",
        ]
        for turn in session.turns:
            speaker = "Partner" if turn.role == "npc" else "Me"
            lines.append(f"- **{speaker}:** {turn.text}")
            if turn.role == "user" and turn.feedback_ko:
                lines.append(f"  - *Feedback:* {turn.feedback_ko}")
            if turn.role == "user" and turn.better_en:
                lines.append(f"  - *Native phrasing:* {turn.better_en}")
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return target

    def _generate_opener(
        self,
        *,
        scenario_title: str,
        scenario_brief: str,
        mission_chunks: list[ChunkItem],
        pressure: str,
        use_llm: bool,
    ) -> tuple[str, str]:
        if use_llm and self._llm is not None and self._llm.is_available():
            profile = PRESSURE_PROFILES[pressure]
            chunk_names = ", ".join(c.chunk for c in mission_chunks[:5])
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are an English roleplay sparring partner for FSI training.\n"
                        f"Style: {profile['instruction']}\n"
                        "Output ONLY 1 to 2 short spoken English sentences to open the scene "
                        "directly in character. No narration, no quotes, no stage directions."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"/no_think\nScenario: {scenario_title}\n"
                        f"Context: {scenario_brief}\n"
                        f"Target phrases the learner wants chances to use: {chunk_names}\n"
                        "Start the conversation right now in character."
                    ),
                },
            ]
            try:
                raw, label = self._llm.generate_chat(
                    messages,
                    max_new_tokens=90,
                    do_sample=True,
                    temperature=0.6,
                )
                cleaned = " ".join(_THINK_RE.sub("", raw).strip().strip('"').split())
                if cleaned:
                    return cleaned, label
            except Exception:
                pass

        # Instant deterministic fallback opener using the first chunk's dialogue trigger
        for item in mission_chunks:
            if item.dialogue_a:
                return item.dialogue_a, "roleplay-offline"
        return (
            f"Hi there — let's jump right into '{scenario_title}'. What seems to be going on?",
            "roleplay-offline",
        )

    def _generate_turn_response(
        self,
        *,
        session: RoleplaySession,
        user_text: str,
        is_final: bool,
        use_llm: bool,
    ) -> tuple[str, str, str, str]:
        if use_llm and self._llm is not None and self._llm.is_available():
            profile = PRESSURE_PROFILES[session.pressure]
            remaining = [
                c.chunk for c in session.mission_chunks if c.chunk not in session.used_chunks
            ]
            closing_note = (
                "This is the final turn: wrap up the scene naturally in 1-2 sentences."
                if is_final
                else "Keep the conversation moving with a realistic follow-up or slight obstacle."
            )
            system_msg = (
                "You are an English FSI roleplay partner AND instant speaking coach.\n"
                f"Scenario: {session.scenario_title} ({session.scenario_brief})\n"
                f"Partner attitude: {profile['instruction']}\n"
                f"Unused target phrases: {', '.join(remaining) or 'all used'}\n"
                f"{closing_note}\n"
                "Respond ONLY with a valid JSON object with exactly 3 string keys:\n"
                '{"reply": "1-2 short natural spoken English sentences in character", '
                '"feedback_ko": "1 concise Korean coaching tip on the learner\'s last line", '
                '"better_en": "a natural native rewrite of the learner\'s last sentence"}'
            )

            messages: list[dict[str, str]] = [{"role": "system", "content": system_msg}]
            for prev in session.turns[-6:]:
                role = "assistant" if prev.role == "npc" else "user"
                messages.append({"role": role, "content": prev.text})
            messages.append({"role": "user", "content": f"/no_think\n{user_text}"})

            try:
                raw, label = self._llm.generate_chat(
                    messages,
                    max_new_tokens=260,
                    do_sample=True,
                    temperature=0.45,
                )
                reply, fb_ko, better_en = _parse_roleplay_json(raw)
                return reply, fb_ko, better_en, label
            except Exception:
                pass

        # Offline fallback response (keeps flow smooth even without LLM weights)
        remaining_items = [c for c in session.mission_chunks if c.chunk not in session.used_chunks]
        if is_final:
            reply = (
                "Got it — thanks for sorting that out with me today. Have a great rest of your day!"
            )
        elif remaining_items and remaining_items[0].dialogue_a:
            reply = f"I see what you mean. {remaining_items[0].dialogue_a}"
        else:
            reply = "That makes sense — could you walk me through what you'd like to do next?"

        if remaining_items:
            hint = remaining_items[0].chunk
            fb_ko = f"좋아요! 다음 턴에서는 '{hint}' 표현을 넣어 자연스럽게 받아쳐 보세요."
        else:
            fb_ko = "미션 표현을 모두 활용했습니다! 아주 자연스럽게 이어가고 있어요."
        return reply, fb_ko, user_text, "roleplay-offline"
