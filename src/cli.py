"""Command-line interface for LangTea."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date as dt_date
from pathlib import Path

from src.audio import load_audio_file
from src.config import AppConfig
from src.engines import (
    EngineMode,
    create_chunk_engine,
    create_speech_engine,
    download_models,
    inspect_runtime_capabilities,
)
from src.exporter import (
    export_anki_file,
    install_pre_commit_hook,
    render_stats_markdown_table,
    save_correction_bundle,
    update_readme_stats,
)
from src.guard import audit_git_staged, audit_public_directory
from src.ingest import ingest_source
from src.repository import GuardViolationError, StudyRepository
from src.schemas import VALID_TRANSCRIPT_KINDS, ChunkDocument, TranscriptDocument
from src.web import run_web_ui


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="langtea",
        description="Local-first English chunk studio with PII & copyright guardrails.",
    )
    sub = parser.add_subparsers(dest="command", required=False)

    # 1. extract
    p_ext = sub.add_parser("extract", help="Extract safe reusable chunks into public study/")
    p_ext.add_argument("source", help="Path to text/subtitle file, YouTube URL, or inline text")
    p_ext.add_argument("--week", type=int, default=1, help="Study week number (default: 1)")
    p_ext.add_argument("--topic", default="", help="Public topic title")
    p_ext.add_argument("--tags", default="", help="Comma-separated tags (e.g. focus,routine)")
    p_ext.add_argument("--count", type=int, default=5, help="Number of chunks to extract")
    p_ext.add_argument("--date", default=dt_date.today().isoformat(), help="YYYY-MM-DD")
    p_ext.add_argument(
        "--engine",
        choices=("auto", "openvino", "heuristic"),
        default="auto",
        help="Inference backend selection",
    )

    # 2. transcribe
    p_stt = sub.add_parser(
        "transcribe",
        help="Transcribe voice recording into strictly private/transcripts/",
    )
    p_stt.add_argument("audio_path", type=Path, help="Path to local audio file (.wav, .m4a, etc.)")
    p_stt.add_argument(
        "--kind",
        "--type",
        dest="kind",
        choices=VALID_TRANSCRIPT_KINDS,
        default="retelling",
        help="Speaking log category",
    )
    p_stt.add_argument("--date", default=dt_date.today().isoformat(), help="YYYY-MM-DD")
    p_stt.add_argument(
        "--engine",
        choices=("auto", "openvino", "heuristic"),
        default="auto",
        help="STT backend selection",
    )

    # 3. bundle
    p_bun = sub.add_parser(
        "bundle",
        help="Generate PII-redacted evening Cloud AI review prompt in private/bundles/",
    )
    p_bun.add_argument("--date", default=dt_date.today().isoformat(), help="YYYY-MM-DD")

    # 4. export
    p_exp = sub.add_parser("export", help="Export public chunks to Anki-ready TSV")
    p_exp.add_argument("--deck", default=None, help="Specific deck ID (e.g. basic-conversation)")
    p_exp.add_argument("--week", type=int, default=None, help="Specific week number (omit for all)")

    # 5. check
    p_chk = sub.add_parser("check", help="Run Privacy & Copyright Guard audit on study/")
    p_chk.add_argument(
        "--staged",
        action="store_true",
        help="Also audit Git staged files (used by pre-commit hook)",
    )

    # 6. stats
    p_sts = sub.add_parser("stats", help="Show study progress and optionally update README.md")
    p_sts.add_argument("--write", action="store_true", help="Write summary table into README.md")

    # 7. hooks
    p_hks = sub.add_parser("hooks", help="Install Git pre-commit guard hook")
    p_hks.add_argument("action", nargs="?", default="install", choices=("install",))

    # 8. models
    p_mod = sub.add_parser("models", help="Inspect or download OpenVINO IR models")
    p_mod.add_argument(
        "--download",
        choices=("llm", "stt", "tts", "all"),
        default=None,
        help="Download pre-quantized OpenVINO models from Hugging Face",
    )
    p_mod.add_argument(
        "--llm-repo",
        default=None,
        help="Override Hugging Face LLM repo (e.g. OpenVINO/Qwen2.5-7B-Instruct-int4-ov)",
    )
    p_mod.add_argument(
        "--stt-repo",
        default=None,
        help="Override Hugging Face STT repo (e.g. OpenVINO/whisper-base-fp16-ov)",
    )
    p_mod.add_argument(
        "--tts-repo",
        default=None,
        help="Override Hugging Face TTS repo (default: OpenVINO/Kokoro-82M-int8-ov)",
    )

    # 9. ui (desktop app by default via pywebview)
    p_ui = sub.add_parser("ui", help="Launch LangTea desktop app (pywebview)")
    p_ui.add_argument("--host", default="127.0.0.1", help="Local bind host (default: 127.0.0.1)")
    p_ui.add_argument(
        "--port",
        type=int,
        default=0,
        help="Local port (0 = auto-select free port for desktop app)",
    )
    p_ui.add_argument(
        "--browser",
        action="store_true",
        help="Open in external web browser instead of native pywebview window",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = AppConfig.load()
    repo = StudyRepository(config.paths)

    try:
        if args.command == "extract":
            clean_text, inferred_topic = ingest_source(args.source, config.paths.raw_input_dir)
            topic = args.topic.strip() or inferred_topic
            tags = [t.strip() for t in args.tags.split(",") if t.strip()]
            engine_mode: EngineMode = args.engine
            engine = create_chunk_engine(config, mode=engine_mode)
            chunks, engine_label = engine.extract_chunks(clean_text, count=args.count)
            doc = ChunkDocument(
                date=args.date,
                week=args.week,
                topic=topic,
                tags=tags,
                chunks=chunks,
            )
            saved_path = repo.save_chunk_document(doc, source_text=clean_text)
            all_docs = [d for _, d in repo.load_chunk_documents()]
            update_readme_stats(config.paths.readme_path, all_docs)
            rel = saved_path.relative_to(config.paths.root).as_posix()
            print(f"[{engine_label}] Saved {len(chunks)} guard-verified chunks -> {rel}")
            return 0

        if args.command == "transcribe":
            pcm_16k, duration_sec = load_audio_file(args.audio_path)
            stt_mode: EngineMode = args.engine
            stt = create_speech_engine(config, mode=stt_mode)
            text, engine_label = stt.transcribe(pcm_16k, duration_sec)
            tr_doc = TranscriptDocument(
                date=args.date,
                kind=args.kind,
                duration_sec=duration_sec,
                text=text,
            )
            saved = repo.save_transcript(tr_doc)
            rel = saved.relative_to(config.paths.root).as_posix()
            print(f"[{engine_label}] Saved private transcript ({duration_sec:.1f}s) -> {rel}")
            return 0

        if args.command == "bundle":
            chunk_docs = [d for _, d in repo.load_chunk_documents(date=args.date)]
            transcripts = [t for _, t in repo.load_transcripts(date=args.date)]
            saved, _content = save_correction_bundle(
                config.paths.bundles_dir,
                date_str=args.date,
                chunk_docs=chunk_docs,
                transcripts=transcripts,
                blocklist=repo.blocklist(),
            )
            rel = saved.relative_to(config.paths.root).as_posix()
            print(f"Created PII-redacted correction bundle -> {rel}")
            return 0

        if args.command == "export":
            docs = [d for _, d in repo.load_chunk_documents(deck=args.deck, week=args.week)]
            out_path, card_count = export_anki_file(
                docs,
                config.paths.exports_dir,
                deck=args.deck,
                week=args.week,
            )
            rel = out_path.relative_to(config.paths.root).as_posix()
            print(f"Exported {card_count} Anki cards -> {rel}")
            return 0

        if args.command == "check":
            report = audit_public_directory(
                config.paths.study_dir,
                config.paths.blocklist_path,
            )
            if args.staged:
                report.merge(audit_git_staged(config.paths.root, config.paths.blocklist_path))

            if report.passed:
                print("Guard check PASSED: public study/ deck is clean of PII and copyright leaks.")
                return 0

            print(f"Guard check FAILED with {report.error_count} error(s):", file=sys.stderr)
            for finding in report.findings:
                print(
                    f"  [{finding.category}] {finding.location}: {finding.message}",
                    file=sys.stderr,
                )
            return 1

        if args.command == "stats":
            docs = [d for _, d in repo.load_chunk_documents()]
            table = render_stats_markdown_table(docs)
            print(table)
            if args.write:
                update_readme_stats(config.paths.readme_path, docs)
                print("\nUpdated README.md progress table.")
            return 0

        if args.command == "hooks":
            hook_path = install_pre_commit_hook(config.paths)
            rel = hook_path.relative_to(config.paths.root).as_posix()
            print(f"Installed Git pre-commit guard hook -> {rel}")
            return 0

        if args.command == "models":
            if args.download:
                items = download_models(
                    config,
                    target=args.download,
                    llm_repo=args.llm_repo,
                    stt_repo=args.stt_repo,
                    tts_repo=args.tts_repo,
                )
                for line in items:
                    print(f"Downloaded: {line}")
                return 0
            caps = inspect_runtime_capabilities(config)
            print(json.dumps(caps, indent=2, ensure_ascii=False))
            return 0

        if args.command is None:
            run_web_ui(config)
            return 0

        if args.command == "ui":
            run_web_ui(
                config,
                host=args.host,
                port=args.port,
                browser_mode=args.browser,
            )
            return 0

    except GuardViolationError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
