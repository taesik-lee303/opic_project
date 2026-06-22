from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from pypdf import PdfReader


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT_DIR = PROJECT_ROOT / "opic_data"
DEFAULT_OUTPUT = Path(__file__).resolve().parent / "rag_output" / "opic_rag_chunks.jsonl"


TOPIC_KEYWORDS = {
    "movies": ["movie", "movies", "film", "cinema", "영화", "영화보기"],
    "parks": ["park", "parks", "공원"],
    "walking": ["walk", "walking", "걷기", "산책"],
    "jogging": ["jogging", "조깅"],
    "domestic travel": ["domestic travel", "travel in korea", "국내 여행", "국내여행"],
    "overseas travel": ["overseas travel", "foreign travel", "해외 여행", "해외여행"],
    "staying at home": ["stay at home", "staying at home", "home vacation", "집에서 보내는 휴가", "집"],
    "TV": ["tv", "television", "티비", "텔레비전", "드라마"],
    "reading": ["reading", "book", "books", "독서", "책"],
    "games": ["game", "games", "gaming", "게임"],
    "sports": ["sports", "스포츠"],
    "recycling": ["recycling", "recycle", "재활용"],
    "bank": ["bank", "은행"],
    "geography": ["geography", "terrain", "지형", "지리"],
    "internet and technology": ["internet", "technology", "online", "인터넷", "기술"],
    "public transportation": ["public transportation", "bus", "subway", "대중교통", "버스", "지하철"],
    "housing": ["housing", "house", "apartment", "주거", "집", "아파트"],
    "holidays": ["holiday", "holidays", "명절", "기념일"],
}


QUESTION_TYPE_KEYWORDS = {
    "Description": ["describe", "description", "what is it like", "묘사", "설명"],
    "Habit": ["usually", "often", "routine", "habit", "보통", "자주", "습관"],
    "Past Experience": ["experience", "memorable", "past", "remember", "경험", "기억"],
    "Unexpected Incident": ["unexpected", "problem", "incident", "trouble", "문제", "돌발"],
    "Role-play: Ask": ["ask me", "questions", "role play", "질문", "질문하기"],
    "Role-play: Resolve": ["solve", "resolve", "solution", "help", "해결"],
    "Role-play: Similar Experience": ["similar experience", "비슷한 경험"],
    "Comparison": ["compare", "past and now", "difference", "비교", "과거와 현재"],
    "Current Issue": ["current issue", "nowadays", "social issue", "최근", "이슈"],
}


ROLE_KEYWORDS = {
    "mock_question": ["모의고사", "question", "questions", "ask me", "tell me", "role play"],
    "sample_answer": ["sample answer", "answer", "답변", "스크립트", "예시"],
    "answer_strategy": ["strategy", "flow", "structure", "전략", "구성", "답변 구조"],
    "sentence_pattern": ["pattern", "grammar", "sentence", "문장", "문법", "패턴"],
    "expression_chunk": ["expression", "phrase", "chunk", "표현", "덩어리", "구문"],
    "rubric": ["rubric", "score", "level", "평가", "채점", "등급"],
    "topic_idea": ["idea", "topic", "survey", "소재", "주제", "말할 거리"],
    "level_criteria": ["im2", "im3", "ih", "al", "레벨", "level"],
}


def normalize_text(text: str) -> str:
    text = text or ""
    text = text.replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def text_quality(text: str) -> tuple[int, list[str]]:
    text = text or ""
    length = len(text.strip())
    if length < 80:
        return 0, ["too_short"]

    flags: list[str] = []
    replacement_ratio = text.count("\ufffd") / max(1, length)
    compat_ideograph_ratio = sum(1 for char in text if 0xF900 <= ord(char) <= 0xFAFF) / max(1, length)
    control_ratio = sum(1 for char in text if ord(char) < 32 and char not in "\n\r\t") / max(1, length)
    spaced_latin_runs = len(re.findall(r"(?:\b[A-Za-z]\s+){8,}[A-Za-z]\b", text))
    useful_ratio = sum(1 for char in text if char.isalnum() or "\uac00" <= char <= "\ud7a3") / max(1, length)

    score = 100
    if replacement_ratio > 0:
        score -= min(40, int(replacement_ratio * 600) + 10)
        flags.append("replacement_chars")
    if compat_ideograph_ratio > 0.015:
        score -= min(55, int(compat_ideograph_ratio * 700))
        flags.append("mojibake_compat_ideographs")
    if control_ratio > 0:
        score -= 30
        flags.append("control_chars")
    if spaced_latin_runs:
        score -= min(45, spaced_latin_runs * 20)
        flags.append("spaced_latin_letters")
    if useful_ratio < 0.35:
        score -= 25
        flags.append("low_useful_char_ratio")
    if length > 5000:
        score -= 10
        flags.append("too_long")

    return max(0, min(100, score)), flags


def score_keywords(text: str, keyword_map: dict[str, list[str]]) -> list[tuple[str, int]]:
    lowered = text.lower()
    scored = []
    for label, keywords in keyword_map.items():
        score = sum(1 for keyword in keywords if keyword.lower() in lowered)
        if score:
            scored.append((label, score))
    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored


def detect_role(source_name: str, text: str) -> str:
    lowered_name = source_name.lower()
    if "모의고사" in source_name or "mock" in lowered_name:
        return "mock_question"
    if "guide" in lowered_name or "가이드" in source_name:
        return "rubric"
    if "context" in lowered_name or "전략" in source_name:
        return "answer_strategy"
    scored = score_keywords(text, ROLE_KEYWORDS)
    return scored[0][0] if scored else "general_reference"


def detect_level_hint(source_name: str, text: str) -> str:
    lowered = f"{source_name} {text}".lower()
    if "level 5" in lowered or "level 6" in lowered or "레벨 5" in source_name or "레벨5" in source_name:
        return "IM3-IH"
    for label in ["AL", "IH", "IM3", "IM2"]:
        if label.lower() in lowered:
            return label
    return ""


def detect_first_label(text: str, keyword_map: dict[str, list[str]]) -> str:
    scored = score_keywords(text, keyword_map)
    return scored[0][0] if scored else ""


def split_text(text: str, max_chars: int = 1400, overlap: int = 160) -> list[str]:
    text = normalize_text(text)
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(len(text), start + max_chars)
        if end < len(text):
            sentence_end = max(
                text.rfind(".", start, end),
                text.rfind("?", start, end),
                text.rfind("!", start, end),
                text.rfind("다.", start, end),
            )
            if sentence_end > start + max_chars // 2:
                end = sentence_end + 1
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(0, end - overlap)
    return chunks


def iter_pdf_chunks(input_dir: Path, max_chars: int, overlap: int, min_quality: int, include_low_quality: bool):
    for pdf_path in sorted(input_dir.glob("*.pdf")):
        reader = PdfReader(str(pdf_path))
        for page_index, page in enumerate(reader.pages, start=1):
            text = normalize_text(page.extract_text() or "")
            if not text:
                continue
            for chunk_index, chunk in enumerate(split_text(text, max_chars=max_chars, overlap=overlap), start=1):
                quality_score, quality_flags = text_quality(chunk)
                if quality_score < min_quality and not include_low_quality:
                    continue
                yield {
                    "id": f"{pdf_path.stem}_p{page_index:03d}_c{chunk_index:02d}",
                    "source_file": pdf_path.name,
                    "page": page_index,
                    "chunk_index": chunk_index,
                    "role": detect_role(pdf_path.name, chunk),
                    "topic": detect_first_label(chunk, TOPIC_KEYWORDS),
                    "question_type": detect_first_label(chunk, QUESTION_TYPE_KEYWORDS),
                    "level_hint": detect_level_hint(pdf_path.name, chunk),
                    "quality_score": quality_score,
                    "quality_flags": quality_flags,
                    "text": chunk,
                }


def build_chunks(input_dir: Path, output_path: Path, max_chars: int, overlap: int, min_quality: int, include_low_quality: bool) -> int:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with output_path.open("w", encoding="utf-8") as handle:
        for row in iter_pdf_chunks(
            input_dir,
            max_chars=max_chars,
            overlap=overlap,
            min_quality=min_quality,
            include_low_quality=include_low_quality,
        ):
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare structured OPIc RAG JSONL chunks from local PDF files.")
    parser.add_argument("--input-dir", default=str(DEFAULT_INPUT_DIR))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--max-chars", type=int, default=1400)
    parser.add_argument("--overlap", type=int, default=160)
    parser.add_argument("--min-quality", type=int, default=60)
    parser.add_argument("--include-low-quality", action="store_true")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    output_path = Path(args.output)
    if not input_dir.exists():
        raise SystemExit(f"Input directory does not exist: {input_dir}")
    count = build_chunks(
        input_dir,
        output_path,
        max(500, args.max_chars),
        max(0, args.overlap),
        max(0, min(100, args.min_quality)),
        args.include_low_quality,
    )
    print(f"Wrote {count} chunks to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
