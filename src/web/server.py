"""Local web router, standard-library HTTP server, and pywebview desktop launcher."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import subprocess
import sys
import threading
import webbrowser
from dataclasses import dataclass, field
from datetime import date as dt_date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from src.audio import load_wav_bytes
from src.config import AppConfig
from src.curriculum import (
    DIFFICULTY_PRESETS,
    build_paced_curriculum,
    load_progress_state,
    save_progress_state,
)
from src.engines import (
    PRESSURE_PROFILES,
    VOICE_CATALOG,
    EngineMode,
    OpenVinoChunkEngine,
    OpenVinoSpeechEngine,
    OpenVinoTtsEngine,
    RoleplayManager,
    create_chunk_engine,
    create_speech_engine,
    inspect_runtime_capabilities,
)
from src.exporter import (
    compute_study_stats,
    export_anki_file,
    render_anki_tsv,
    save_correction_bundle,
    update_readme_stats,
)
from src.guard import (
    audit_git_staged,
    audit_public_directory,
    validate_chunk_document,
)
from src.ingest import ingest_source
from src.parser import render_chunk_markdown
from src.repository import GuardViolationError, StudyRepository
from src.schemas import (
    CURRICULUM_DECK_IDS,
    DEFAULT_CURRICULUM_DECK,
    USER_NOTES_DECK,
    VALID_TRANSCRIPT_KINDS,
    ChunkDocument,
    ChunkItem,
    TranscriptDocument,
    TranscriptKind,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_BODY_BYTES = 32 * 1024 * 1024


@dataclass(slots=True)
class HttpResponse:
    """Transport-independent HTTP response."""

    status: int
    body: bytes
    content_type: str
    headers: dict[str, str] = field(default_factory=dict)

    @classmethod
    def json(cls, status: int, payload: dict[str, Any]) -> HttpResponse:
        return cls(
            status=status,
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            content_type="application/json; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )


def _parse_doc_payload(payload: dict[str, Any]) -> ChunkDocument:
    raw_chunks = payload.get("chunks") or []
    chunks = [ChunkItem.from_dict(item) for item in raw_chunks if isinstance(item, dict)]
    raw_tags = payload.get("tags") or []
    if isinstance(raw_tags, str):
        tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
    else:
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]

    deck = str(payload.get("deck") or USER_NOTES_DECK).strip() or USER_NOTES_DECK
    raw_day = payload.get("day")
    day = int(raw_day) if raw_day not in (None, "") else None

    return ChunkDocument(
        deck=deck,
        date=str(payload.get("date") or dt_date.today().isoformat()).strip(),
        week=max(1, int(payload.get("week") or 1)),
        day=day,
        topic=str(payload.get("topic") or "Study Notes").strip(),
        tags=tags,
        chunks=chunks,
    )


def _open_local_directory(folder: Path) -> None:
    """Open a local workspace folder in the OS file manager."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(folder))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])


class StudioApp:
    """Pure Python request router for LangTea."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.repo = StudyRepository(config.paths)
        self.llm = OpenVinoChunkEngine(config)
        self.stt = OpenVinoSpeechEngine(config)
        self.tts = OpenVinoTtsEngine(config)
        self.roleplay = RoleplayManager(self.llm, config.paths.roleplays_dir)

    def dispatch(self, method: str, raw_url: str, body_bytes: bytes = b"") -> HttpResponse:
        parsed = urlparse(raw_url)
        route = parsed.path
        query = parse_qs(parsed.query)

        try:
            if method == "GET":
                return self._handle_get(route, query)
            if method == "DELETE":
                return self._handle_delete(route, query)
            if method == "POST":
                payload = self._decode_json(body_bytes)
                return self._handle_post(route, payload)
            return HttpResponse.json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "Unsupported method"})
        except FileNotFoundError as exc:
            return HttpResponse.json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except GuardViolationError as exc:
            return HttpResponse.json(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                {"error": str(exc), "guard_report": exc.report.to_dict()},
            )
        except Exception as exc:
            return HttpResponse.json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    @staticmethod
    def _decode_json(body_bytes: bytes) -> dict[str, Any]:
        if not body_bytes:
            return {}
        if len(body_bytes) > MAX_BODY_BYTES:
            raise ValueError("Payload exceeds maximum allowed size.")
        parsed = json.loads(body_bytes.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("JSON body must be an object.")
        return parsed

    def _serve_static(self, route: str) -> HttpResponse:
        rel = "index.html" if route in ("", "/") else route.lstrip("/")
        candidate = (STATIC_DIR / rel).resolve()
        if STATIC_DIR not in candidate.parents and candidate != STATIC_DIR / "index.html":
            return HttpResponse.json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
        if not candidate.is_file():
            return HttpResponse.json(HTTPStatus.NOT_FOUND, {"error": "Asset not found"})

        mime, _ = mimetypes.guess_type(str(candidate))
        ctype = mime or "application/octet-stream"
        if ctype.startswith(("text/", "application/javascript", "application/json")):
            ctype = f"{ctype}; charset=utf-8"
        return HttpResponse(
            status=HTTPStatus.OK,
            body=candidate.read_bytes(),
            content_type=ctype,
            headers={"Cache-Control": "no-cache"},
        )

    def _handle_get(self, route: str, query: dict[str, list[str]]) -> HttpResponse:
        if route == "/api/status":
            docs = [doc for _, doc in self.repo.load_chunk_documents()]
            transcripts = self.repo.load_transcripts()
            prog = load_progress_state(self.repo.progress_path)
            guard_audit = audit_public_directory(
                self.config.paths.study_dir,
                self.config.paths.blocklist_path,
            )
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "capabilities": inspect_runtime_capabilities(self.config),
                    "stats": compute_study_stats(docs),
                    "decks": self.repo.list_decks_summary(),
                    "learned_count": len(prog.learned_chunks or set()),
                    "transcript_count": len(transcripts),
                    "guard_passed": guard_audit.passed,
                    "guard_errors": guard_audit.error_count,
                    "today": dt_date.today().isoformat(),
                },
            )

        if route == "/api/decks/catalog":
            return HttpResponse.json(HTTPStatus.OK, {"decks": self.repo.list_decks_summary()})

        if route == "/api/tts/voices":
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "available": self.tts.is_available(),
                    "voices": list(VOICE_CATALOG),
                },
            )

        if route == "/api/roleplay/scenarios":
            deck_summaries = self.repo.list_decks_summary()
            deck_name_map = {str(d["id"]): str(d["name"]) for d in deck_summaries}
            scenarios: list[dict[str, object]] = []
            for deck_id in CURRICULUM_DECK_IDS:
                for _path, doc in self.repo.load_chunk_documents(deck=deck_id):
                    scenarios.append(
                        {
                            "deck": deck_id,
                            "deck_name": deck_name_map.get(deck_id, deck_id),
                            "week": doc.week,
                            "day": doc.day or 1,
                            "topic": doc.topic,
                            "tags": doc.tags,
                            "chunk_count": len(doc.chunks),
                        }
                    )
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "llm_ready": self.llm.is_available(),
                    "stt_ready": self.config.paths.stt_model_dir.is_dir()
                    and any(self.config.paths.stt_model_dir.glob("*.xml")),
                    "tts_ready": self.tts.is_available(),
                    "pressures": list(PRESSURE_PROFILES.values()),
                    "scenarios": scenarios,
                },
            )

        if route == "/api/curriculum":
            deck_id = query.get("deck", [DEFAULT_CURRICULUM_DECK])[0] or DEFAULT_CURRICULUM_DECK
            prog = load_progress_state(self.repo.progress_path)
            diff_override = query.get("difficulty", [""])[0]
            custom_override = query.get("custom_daily", [""])[0]
            if diff_override:
                prog.difficulty = diff_override
            if custom_override:
                prog.custom_daily_chunks = max(1, min(40, int(custom_override)))

            docs = [doc for _, doc in self.repo.load_chunk_documents(deck=deck_id)]
            plan = build_paced_curriculum(
                docs,
                daily_chunks=prog.resolved_daily_chunks(),
                learned_chunks=prog.learned_chunks,
            )
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "deck": deck_id,
                    "difficulty": prog.difficulty,
                    "custom_daily_chunks": prog.custom_daily_chunks,
                    **plan,
                },
            )

        if route == "/api/decks":
            deck_param = query.get("deck", [""])[0] or None
            week_param = query.get("week", [""])[0]
            week = int(week_param) if week_param else None
            entries = []
            study_root = self.config.paths.study_dir.resolve()
            for path, doc in self.repo.load_chunk_documents(deck=deck_param, week=week):
                rel_path = path.resolve().relative_to(study_root).as_posix()
                entries.append(
                    {
                        "rel_path": rel_path,
                        "deck": doc.deck,
                        "date": doc.date,
                        "week": doc.week,
                        "day": doc.day,
                        "topic": doc.topic,
                        "tags": doc.tags,
                        "chunk_count": len(doc.chunks),
                        "guard_verified": doc.guard_verified,
                    }
                )
            return HttpResponse.json(HTTPStatus.OK, {"items": entries})

        if route == "/api/decks/item":
            rel_path = query.get("path", [""])[0]
            path, doc = self.repo.load_single_chunk_document(rel_path)
            study_root = self.config.paths.study_dir.resolve()
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "rel_path": path.resolve().relative_to(study_root).as_posix(),
                    "doc": doc.to_dict(),
                    "markdown": render_chunk_markdown(doc),
                },
            )

        if route == "/api/transcripts":
            date_filter = query.get("date", [""])[0] or None
            items = [
                {"filename": path.name, **tr.to_dict()}
                for path, tr in self.repo.load_transcripts(date=date_filter)
            ]
            return HttpResponse.json(
                HTTPStatus.OK,
                {"visibility": "private (git-ignored)", "items": items},
            )

        if route == "/api/export/anki":
            deck_param = query.get("deck", [""])[0] or None
            week_param = query.get("week", [""])[0]
            week = int(week_param) if week_param else None
            docs = [doc for _, doc in self.repo.load_chunk_documents(deck=deck_param, week=week)]
            saved_path, _ = export_anki_file(
                docs,
                self.config.paths.exports_dir,
                deck=deck_param,
                week=week,
            )
            tsv_text, _ = render_anki_tsv(docs, deck_name="LangTea")
            return HttpResponse(
                status=HTTPStatus.OK,
                body=tsv_text.encode("utf-8"),
                content_type="text/tab-separated-values; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{saved_path.name}"'},
            )

        if route == "/api/guard/audit":
            pub_report = audit_public_directory(
                self.config.paths.study_dir,
                self.config.paths.blocklist_path,
            )
            pub_report.merge(
                audit_git_staged(self.config.paths.root, self.config.paths.blocklist_path)
            )
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "report": pub_report.to_dict(),
                    "blocklist_raw": self.repo.read_blocklist_raw(),
                    "blocklist_count": len(self.repo.blocklist()),
                },
            )

        if not route.startswith("/api/"):
            return self._serve_static(route)

        return HttpResponse.json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {route}"})

    def _handle_delete(self, route: str, query: dict[str, list[str]]) -> HttpResponse:
        if route == "/api/decks/item":
            rel_path = query.get("path", [""])[0]
            self.repo.delete_chunk_document(rel_path)
            all_docs = [doc for _, doc in self.repo.load_chunk_documents()]
            update_readme_stats(self.config.paths.readme_path, all_docs)
            return HttpResponse.json(HTTPStatus.OK, {"deleted": rel_path})
        return HttpResponse.json(HTTPStatus.NOT_FOUND, {"error": "Unknown DELETE endpoint"})

    def _handle_post(self, route: str, body: dict[str, Any]) -> HttpResponse:
        if route == "/api/curriculum/pace":
            prog = load_progress_state(self.repo.progress_path)
            difficulty = str(body.get("difficulty") or "standard").strip()
            if difficulty not in DIFFICULTY_PRESETS and difficulty != "custom":
                difficulty = "standard"
            prog.difficulty = difficulty
            if body.get("custom_daily_chunks") is not None:
                prog.custom_daily_chunks = max(1, min(40, int(body["custom_daily_chunks"])))
            save_progress_state(self.repo.progress_path, prog)

            deck_id = str(body.get("deck") or DEFAULT_CURRICULUM_DECK).strip()
            docs = [doc for _, doc in self.repo.load_chunk_documents(deck=deck_id)]
            plan = build_paced_curriculum(
                docs,
                daily_chunks=prog.resolved_daily_chunks(),
                learned_chunks=prog.learned_chunks,
            )
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "deck": deck_id,
                    "difficulty": prog.difficulty,
                    "custom_daily_chunks": prog.custom_daily_chunks,
                    **plan,
                },
            )

        if route == "/api/curriculum/progress":
            prog = load_progress_state(self.repo.progress_path)
            learned = prog.learned_chunks or set()
            raw_chunks = body.get("chunks") or []
            completed = bool(body.get("completed", True))
            for item in raw_chunks:
                norm = str(item).strip().lower()
                if not norm:
                    continue
                if completed:
                    learned.add(norm)
                else:
                    learned.discard(norm)
            prog.learned_chunks = learned
            save_progress_state(self.repo.progress_path, prog)
            return HttpResponse.json(
                HTTPStatus.OK,
                {"learned_count": len(learned), "completed": completed},
            )

        if route == "/api/extract/preview":
            raw_source = str(body.get("source") or "").strip()
            count = max(1, min(10, int(body.get("count") or 5)))
            week = max(1, int(body.get("week") or 1))
            date_str = str(body.get("date") or dt_date.today().isoformat()).strip()
            engine_mode: EngineMode = str(body.get("engine") or "auto")  # type: ignore[assignment]

            clean_text, inferred_topic = ingest_source(raw_source, self.config.paths.raw_input_dir)
            topic = str(body.get("topic") or "").strip() or inferred_topic
            raw_tags = body.get("tags") or []
            tags = (
                [t.strip() for t in raw_tags.split(",") if t.strip()]
                if isinstance(raw_tags, str)
                else [str(t).strip() for t in raw_tags if str(t).strip()]
            )

            if (engine_mode == "auto" and self.llm.is_available()) or engine_mode == "openvino":
                items, engine_label = self.llm.extract_chunks(clean_text, count=count)
            else:
                engine = create_chunk_engine(self.config, mode=engine_mode)
                items, engine_label = engine.extract_chunks(clean_text, count=count)
            doc = ChunkDocument(
                deck=USER_NOTES_DECK,
                date=date_str,
                week=week,
                topic=topic,
                tags=tags,
                chunks=items,
            )
            report = validate_chunk_document(
                doc,
                source_text=clean_text,
                blocklist=self.repo.blocklist(),
            )
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "doc": doc.to_dict(),
                    "engine_used": engine_label,
                    "source_text": clean_text,
                    "guard_report": report.to_dict(),
                },
            )

        if route == "/api/guard/validate":
            doc = _parse_doc_payload(body.get("doc") or {})
            source_text = str(body.get("source_text") or "") or None
            report = validate_chunk_document(
                doc,
                source_text=source_text,
                blocklist=self.repo.blocklist(),
            )
            return HttpResponse.json(HTTPStatus.OK, {"guard_report": report.to_dict()})

        if route == "/api/decks/save":
            doc = _parse_doc_payload(body.get("doc") or {})
            source_text = str(body.get("source_text") or "") or None
            filename = str(body.get("filename") or "").strip() or None
            saved_path = self.repo.save_chunk_document(
                doc,
                source_text=source_text,
                filename=filename,
            )
            all_docs = [d for _, d in self.repo.load_chunk_documents()]
            update_readme_stats(self.config.paths.readme_path, all_docs)
            rel_path = (
                saved_path.resolve().relative_to(self.config.paths.study_dir.resolve()).as_posix()
            )
            return HttpResponse.json(
                HTTPStatus.OK,
                {"saved": True, "rel_path": rel_path, "filename": saved_path.name},
            )

        if route == "/api/transcribe":
            wav_b64 = str(body.get("wav_base64") or "").strip()
            raw_kind = str(body.get("kind") or "retelling").strip()
            kind: TranscriptKind = (
                raw_kind if raw_kind in VALID_TRANSCRIPT_KINDS else "retelling"  # type: ignore[assignment]
            )
            date_str = str(body.get("date") or dt_date.today().isoformat()).strip()
            engine_mode_stt: EngineMode = str(body.get("engine") or "auto")  # type: ignore[assignment]

            if not wav_b64:
                raise ValueError("Missing wav_base64 audio payload.")
            pcm_16k, duration_sec = load_wav_bytes(base64.b64decode(wav_b64))
            has_stt = self.config.paths.stt_model_dir.is_dir() and any(
                self.config.paths.stt_model_dir.glob("*.xml")
            )
            if (engine_mode_stt == "auto" and has_stt) or engine_mode_stt == "openvino":
                text, engine_used = self.stt.transcribe(pcm_16k, duration_sec)
            else:
                stt_engine = create_speech_engine(self.config, mode=engine_mode_stt)
                text, engine_used = stt_engine.transcribe(pcm_16k, duration_sec)
            tr_doc = TranscriptDocument(
                date=date_str,
                kind=kind,
                duration_sec=duration_sec,
                text=text,
            )
            saved = self.repo.save_transcript(tr_doc)
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "saved_filename": saved.name,
                    "engine_used": engine_used,
                    "transcript": tr_doc.to_dict(),
                },
            )

        if route == "/api/transcripts/manual":
            text = str(body.get("text") or "").strip()
            if not text:
                raise ValueError("Transcript text cannot be empty.")
            raw_kind = str(body.get("kind") or "retelling").strip()
            kind_manual: TranscriptKind = (
                raw_kind if raw_kind in VALID_TRANSCRIPT_KINDS else "retelling"  # type: ignore[assignment]
            )
            date_str = str(body.get("date") or dt_date.today().isoformat()).strip()
            duration_sec = float(body.get("duration_sec") or 0.0)
            tr_doc = TranscriptDocument(
                date=date_str,
                kind=kind_manual,
                duration_sec=duration_sec,
                text=text,
            )
            saved = self.repo.save_transcript(tr_doc)
            return HttpResponse.json(
                HTTPStatus.OK,
                {"saved_filename": saved.name, "transcript": tr_doc.to_dict()},
            )

        if route == "/api/export/anki-save":
            raw_deck = str(body.get("deck") or "").strip() or None
            raw_week = body.get("week")
            week = int(raw_week) if raw_week not in (None, "") else None
            docs = [doc for _, doc in self.repo.load_chunk_documents(deck=raw_deck, week=week)]
            saved_path, card_count = export_anki_file(
                docs,
                self.config.paths.exports_dir,
                deck=raw_deck,
                week=week,
            )
            rel_path = saved_path.resolve().relative_to(self.config.paths.root.resolve()).as_posix()
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "saved_path": rel_path,
                    "filename": saved_path.name,
                    "card_count": card_count,
                },
            )

        if route == "/api/export/bundle":
            date_str = str(body.get("date") or dt_date.today().isoformat()).strip()
            chunk_docs = [doc for _, doc in self.repo.load_chunk_documents(date=date_str)]
            transcripts = [tr for _, tr in self.repo.load_transcripts(date=date_str)]
            bundle_path, bundle_text = save_correction_bundle(
                self.config.paths.bundles_dir,
                date_str=date_str,
                chunk_docs=chunk_docs,
                transcripts=transcripts,
                blocklist=self.repo.blocklist(),
            )
            rel_path = (
                bundle_path.resolve().relative_to(self.config.paths.root.resolve()).as_posix()
            )
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "date": date_str,
                    "saved_filename": bundle_path.name,
                    "saved_path": rel_path,
                    "bundle_text": bundle_text,
                },
            )

        if route == "/api/open-folder":
            target = str(body.get("target") or "exports").strip().lower()
            folder_map = {
                "exports": self.config.paths.exports_dir,
                "bundles": self.config.paths.bundles_dir,
                "transcripts": self.config.paths.transcripts_dir,
                "roleplays": self.config.paths.roleplays_dir,
                "study": self.config.paths.study_dir,
                "models": self.config.paths.models_dir,
            }
            chosen = folder_map.get(target)
            if chosen is None:
                raise ValueError(f"Unknown folder target: {target}")
            _open_local_directory(chosen)
            return HttpResponse.json(HTTPStatus.OK, {"opened": chosen.as_posix()})

        if route == "/api/tts/speak":
            text = str(body.get("text") or "").strip()
            voice = str(body.get("voice") or "af_heart").strip()
            speed = float(body.get("speed") or 1.0)
            wav_bytes = self.tts.synthesize_wav(text, voice_id=voice, speed=speed)
            return HttpResponse(
                status=HTTPStatus.OK,
                body=wav_bytes,
                content_type="audio/wav",
                headers={"Cache-Control": "no-store"},
            )

        if route == "/api/tts/dialogue":
            line_a = str(body.get("line_a") or "").strip()
            line_b = str(body.get("line_b") or "").strip()
            voice = str(body.get("voice") or "af_heart").strip()
            speed = float(body.get("speed") or 1.0)
            wav_bytes = self.tts.synthesize_dialogue_wav(
                line_a,
                line_b,
                voice_id=voice,
                speed=speed,
            )
            return HttpResponse(
                status=HTTPStatus.OK,
                body=wav_bytes,
                content_type="audio/wav",
                headers={"Cache-Control": "no-store"},
            )

        if route == "/api/roleplay/start":
            pressure = str(body.get("pressure") or "realistic").strip()
            max_turns = max(3, min(10, int(body.get("max_turns") or 6)))
            use_llm = str(body.get("engine") or "auto") != "heuristic"

            mission_items: list[ChunkItem] = []
            scenario_title = str(body.get("scenario_title") or "").strip()
            scenario_brief = str(body.get("scenario_brief") or "").strip()

            raw_missions = body.get("mission_chunks")
            if isinstance(raw_missions, list) and raw_missions:
                mission_items = [
                    ChunkItem.from_dict(m) for m in raw_missions if isinstance(m, dict)
                ]
            else:
                deck_id = str(body.get("deck") or DEFAULT_CURRICULUM_DECK).strip()
                day_no = int(body.get("day") or 1)
                docs = [doc for _, doc in self.repo.load_chunk_documents(deck=deck_id)]
                chosen = next((d for d in docs if d.day == day_no), docs[0] if docs else None)
                if chosen is not None:
                    scenario_title = scenario_title or chosen.topic
                    tags_str = ", ".join(chosen.tags)
                    scenario_brief = scenario_brief or (
                        f"Everyday English roleplay around '{chosen.topic}' ({tags_str})"
                    )
                    mission_items = list(chosen.chunks[:5])

            if not scenario_title:
                scenario_title = "Free English Conversation"
            if not scenario_brief:
                scenario_brief = scenario_title

            session = self.roleplay.start_session(
                scenario_title=scenario_title,
                scenario_brief=scenario_brief,
                mission_chunks=mission_items,
                pressure=pressure,
                max_turns=max_turns,
                use_llm=use_llm,
            )
            return HttpResponse.json(HTTPStatus.OK, {"session": session.to_dict()})

        if route == "/api/roleplay/turn":
            session_id = str(body.get("session_id") or "").strip()
            user_text = str(body.get("text") or "").strip()
            wav_b64 = str(body.get("wav_base64") or "").strip()
            use_llm = str(body.get("engine") or "auto") != "heuristic"

            if not user_text and wav_b64:
                pcm_16k, duration_sec = load_wav_bytes(base64.b64decode(wav_b64))
                has_stt = self.config.paths.stt_model_dir.is_dir() and any(
                    self.config.paths.stt_model_dir.glob("*.xml")
                )
                if has_stt:
                    user_text, _ = self.stt.transcribe(pcm_16k, duration_sec)
                else:
                    stt_fb = create_speech_engine(self.config, mode="heuristic")
                    user_text, _ = stt_fb.transcribe(pcm_16k, duration_sec)

            if not user_text:
                raise ValueError("음성 또는 텍스트 대답이 비어 있습니다.")

            session = self.roleplay.submit_user_turn(
                session_id,
                user_text,
                use_llm=use_llm,
            )
            return HttpResponse.json(
                HTTPStatus.OK,
                {"transcribed_text": user_text, "session": session.to_dict()},
            )

        if route == "/api/roleplay/save":
            session_id = str(body.get("session_id") or "").strip()
            saved = self.roleplay.save_private_log(session_id)
            rel_path = saved.resolve().relative_to(self.config.paths.root.resolve()).as_posix()
            return HttpResponse.json(
                HTTPStatus.OK,
                {"saved_path": rel_path, "filename": saved.name},
            )

        if route == "/api/guard/blocklist":
            raw_content = str(body.get("content") or "")
            self.repo.write_blocklist_raw(raw_content)
            audit = audit_public_directory(
                self.config.paths.study_dir,
                self.config.paths.blocklist_path,
            )
            return HttpResponse.json(
                HTTPStatus.OK,
                {
                    "saved": True,
                    "blocklist_count": len(self.repo.blocklist()),
                    "report": audit.to_dict(),
                },
            )

        return HttpResponse.json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {route}"})


def _make_handler(app: StudioApp) -> type[BaseHTTPRequestHandler]:
    class LangTeaRequestHandler(BaseHTTPRequestHandler):
        server_version = "LangTea/0.2"

        def log_message(self, format: str, *args: object) -> None:
            _ = (format, args)

        def _forward(self, method: str) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length > 0 else b""
            resp = app.dispatch(method, self.path, body)
            self.send_response(resp.status)
            self.send_header("Content-Type", resp.content_type)
            self.send_header("Content-Length", str(len(resp.body)))
            for key, val in resp.headers.items():
                self.send_header(key, val)
            self.end_headers()
            self.wfile.write(resp.body)

        def do_GET(self) -> None:
            self._forward("GET")

        def do_POST(self) -> None:
            self._forward("POST")

        def do_DELETE(self) -> None:
            self._forward("DELETE")

    return LangTeaRequestHandler


def create_http_server(
    config: AppConfig,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
) -> ThreadingHTTPServer:
    """Instantiate a ThreadingHTTPServer bound to the requested local interface."""
    app = StudioApp(config)
    return ThreadingHTTPServer((host, port), _make_handler(app))


def run_web_ui(
    config: AppConfig,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    browser_mode: bool = False,
) -> None:
    """Launch LangTea as a native pywebview desktop window (or browser fallback)."""
    chosen_port = port if port > 0 else (8765 if browser_mode else 0)
    server = create_http_server(config, host=host, port=chosen_port)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"

    if not browser_mode:
        try:
            import webview  # type: ignore[import-not-found]
        except ImportError:
            browser_mode = True
        else:
            webview_dir = config.paths.private_dir / "webview_profile"
            webview_dir.mkdir(parents=True, exist_ok=True)
            server_thread = threading.Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            try:
                webview.create_window(
                    title="LangTea",
                    url=url,
                    width=1020,
                    height=820,
                    min_size=(680, 560),
                    background_color="#161616",
                    text_select=True,
                )
                webview.start(private_mode=False, storage_path=str(webview_dir))
            finally:
                server.shutdown()
                server.server_close()
            return

    print(f"LangTea running at {url} (local-only, press Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping LangTea.")
    finally:
        server.server_close()
