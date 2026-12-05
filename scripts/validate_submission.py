"""Submission validation script checking GEMINI.md Sec. 13, 14, 15, and 19.3 compliance."""

import re
import sys
from pathlib import Path

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")

REQUIRED_FILES = [
    "README.md",
    "SUBMISSION.md",
    "GEMINI.md",
    "Dockerfile",
    "Makefile",
    "pyproject.toml",
    "uv.lock",
    "docker-compose.yml",
    ".env.example",
    ".gitignore",
    "frontend/package.json",
    "frontend/package-lock.json",
    "data/sample/sample_market_24m.csv",
    "data/README.md",
    "docs/BASELINE_AUDIT.md",
    "docs/REQUIREMENT_TRACEABILITY.md",
    "docs/QUALITY_AUDIT.md",
    "docs/BUG_REGISTER.md",
    "docs/AI_ASSISTANCE_LOG.md",
    "docs/STITCH_DESIGNS.md",
    "docs/BENCHMARKS.md",
    "docs/TECHNICAL_DEFENSE.md",
    "scripts/initialize_database.py",
    "scripts/generate_sample_data.py",
    "scripts/run_simulation.py",
    "scripts/launch_app.py",
    "scripts/benchmark_evaluation.py",
    "scripts/validate_submission.py",
]

REQUIRED_SUBMISSION_HEADERS = [
    "## Submission Header",
    "## 1. Problem Definition",
    "## 2. Solution Approach with Use Case",
    "## 3. User Interface Design",
    "## 4. System Architecture & Technical Approach",
    "## 5. Invariants, Concurrency & Edge Conditions",
    "## 6. Empirical Benchmarks & Performance Metrics",
    "## 7. Trade-Off Analysis & Scalability Limits",
    "## 8. AI Assistance Audit Log",
]


def _scan_emojis(paths: list[Path]) -> list[str]:
    hits: list[str] = []
    for base in paths:
        if base.is_file():
            targets = [base]
        elif base.is_dir():
            targets = [
                p
                for p in base.rglob("*")
                if p.is_file()
                and p.suffix in {".py", ".ts", ".tsx", ".css", ".html", ".md"}
                and "node_modules" not in p.parts
                and ".venv" not in p.parts
            ]
        else:
            continue
        for p in targets:
            text = p.read_text(encoding="utf-8", errors="ignore")
            for idx, line in enumerate(text.splitlines(), 1):
                if EMOJI_RE.search(line):
                    hits.append(f"{p}:{idx}")
    return hits


def main() -> int:
    errors: list[str] = []

    for rel in REQUIRED_FILES:
        if not Path(rel).exists():
            errors.append(f"Missing required artifact: {rel}")

    sub_path = Path("SUBMISSION.md")
    word_count = 0
    if sub_path.exists():
        sub_text = sub_path.read_text(encoding="utf-8")
        word_count = len(sub_text.split())
        if word_count > 800:
            errors.append(f"SUBMISSION.md exceeds 800 words: {word_count} words")
        for header in REQUIRED_SUBMISSION_HEADERS:
            if header not in sub_text:
                errors.append(f"SUBMISSION.md missing section header: {header}")

    emoji_hits = _scan_emojis(
        [
            Path("src"),
            Path("frontend/src"),
            Path("scripts"),
            Path("README.md"),
            Path("SUBMISSION.md"),
        ]
    )
    if emoji_hits:
        errors.append(f"Emoji detected in files: {emoji_hits[:10]}")

    if errors:
        for e in errors:
            print(f"VALIDATION ERROR: {e}", file=sys.stderr)
        return 1

    print(
        f"Submission validation PASSED (SUBMISSION.md words={word_count}/800, "
        f"required_files={len(REQUIRED_FILES)}, zero_emojis=True)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
