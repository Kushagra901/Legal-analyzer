"""
Helper CLI for printing extracted_text.content with [start:end] character offsets
and validating manual QA labels in evals/datasets/qa_manual.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.ocr_service import OCRService  # noqa: E402

VALID_QA_TYPES = frozenset(
    {"lookup", "obligation", "termination", "liability", "definition", "multi_hop", "unanswerable"}
)


def extract_document_text(doc_path: Path) -> str:
    """Extract normalized document text using the live OCRService pipeline."""
    text, _, _ = OCRService().process_document(str(doc_path))
    return text or ""


def print_with_offsets(doc_path: Path, find_query: str | None = None) -> None:
    """Print paragraphs/lines or matching substring locations with exact [start:end] offsets."""
    text = extract_document_text(doc_path)
    print(f"Document: {doc_path} ({len(text)} chars)")

    if find_query:
        lowered = text.lower()
        needle = find_query.lower()
        cursor = 0
        hits = 0
        while True:
            idx = lowered.find(needle, cursor)
            if idx == -1:
                break
            hits += 1
            ctx_start = max(0, idx - 60)
            ctx_end = min(len(text), idx + len(find_query) + 60)
            snippet = text[ctx_start:ctx_end].replace("\n", "\\n")
            print(f"MATCH #{hits}: [{idx}:{idx + len(find_query)}] ...{snippet}...")
            cursor = idx + 1
        if hits == 0:
            print("No substring matches found.")
        return

    pos = 0
    for line in text.splitlines(keepends=True):
        end = pos + len(line)
        stripped = line.strip()
        if stripped:
            print(f"[{pos}:{pos + len(line.rstrip())}] {stripped}")
        pos = end


def validate_manual_jsonl(jsonl_path: Path, repo_root: Path) -> int:
    """
    Validate manual QA JSONL items against Section 7.2 B schema and measure
    second-labeler span agreement when duplicate question pairs exist.
    Returns count of valid items.
    """
    if not jsonl_path.exists():
        raise FileNotFoundError(f"Manual QA file not found: {jsonl_path}")

    from evals.metrics import is_chunk_hit

    items: list[dict] = []
    text_cache: dict[str, str] = {}
    with open(jsonl_path, encoding="utf-8") as f:
        for line_no, raw in enumerate(f, start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            row = json.loads(stripped)
            for req in ("id", "doc", "question", "type", "answerable", "gold_spans", "gold_answer", "labeler"):
                if req not in row:
                    raise ValueError(f"Line {line_no}: missing required key '{req}'")
            if row["type"] not in VALID_QA_TYPES:
                raise ValueError(f"Line {line_no}: invalid type '{row['type']}'")

            doc_rel = str(row["doc"])
            if doc_rel not in text_cache:
                doc_file = repo_root / doc_rel
                if not doc_file.exists():
                    raise FileNotFoundError(f"Line {line_no}: missing referenced doc '{doc_rel}'")
                text_cache[doc_rel] = extract_document_text(doc_file)
            full_text = text_cache[doc_rel]

            for span in row["gold_spans"]:
                s, e = int(span["start"]), int(span["end"])
                if s < 0 or e <= s or e > len(full_text):
                    raise ValueError(f"Line {line_no}: out-of-bounds span [{s}, {e}) for {doc_rel}")
            items.append(row)

    # Measure second-labeler overlap agreement when duplicate (doc, question) pairs exist
    by_q: dict[tuple[str, str], list[dict]] = {}
    for row in items:
        by_q.setdefault((row["doc"], row["question"].strip().lower()), []).append(row)
    paired = [rows for rows in by_q.values() if len({r["labeler"] for r in rows}) >= 2]
    if paired:
        agreed = 0
        for rows in paired:
            a_spans = [(int(g["start"]), int(g["end"])) for g in rows[0]["gold_spans"]]
            b_spans = [(int(g["start"]), int(g["end"])) for g in rows[1]["gold_spans"]]
            if not a_spans and not b_spans:
                agreed += 1
            elif any(is_chunk_hit(a, b) for a in a_spans for b in b_spans):
                agreed += 1
        print(f"Re-labeler agreement: {agreed}/{len(paired)} ({100.0 * agreed / len(paired):.1f}%).")

    print(f"Validated {len(items)} manual QA items in {jsonl_path}.")
    return len(items)


def main() -> None:
    """CLI entrypoint for offset inspection and manual QA validation."""
    parser = argparse.ArgumentParser(description="Inspect document character offsets or validate qa_manual.jsonl.")
    parser.add_argument("--doc", help="Path to a document in test-documents/")
    parser.add_argument("--find", help="Optional case-insensitive substring to locate offsets for")
    parser.add_argument("--validate", help="Optional path to qa_manual.jsonl to validate")
    args = parser.parse_args()

    repo_root = BACKEND_DIR.parent
    if args.validate:
        validate_manual_jsonl(Path(args.validate), repo_root=repo_root)
    elif args.doc:
        doc_path = Path(args.doc)
        if not doc_path.is_absolute():
            candidate = repo_root / doc_path
            doc_path = candidate if candidate.exists() else doc_path
        print_with_offsets(doc_path, find_query=args.find)
    else:
        parser.error("Provide --doc <path> or --validate <jsonl_path>")


if __name__ == "__main__":
    main()
