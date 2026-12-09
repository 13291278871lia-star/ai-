#!/usr/bin/env python3
"""Transcribe the downloaded signing-case recordings locally.

The audio never leaves this machine.  The output is deliberately separate
from the questionnaire cache so a transcript can be reviewed without
overwriting the original submission.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path


SECTION_LABELS = {
    "before": "見客前／個案來源",
    "during-need": "需求分析與方案切入",
    "during-objection": "客戶異議與處理",
    "during-signing": "推進及簽單過程",
    "after": "簽單後跟進",
    "sign-result": "成交結果補充",
}


def read_index(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def transcribe(model, row: dict[str, str], prompt: str) -> dict:
    audio = Path(row["local_path"])
    segments, info = model.transcribe(
        str(audio),
        language="zh",
        task="transcribe",
        beam_size=5,
        best_of=5,
        temperature=0,
        vad_filter=True,
        condition_on_previous_text=False,
        initial_prompt=prompt,
        word_timestamps=True,
    )
    output_segments = []
    text_parts = []
    for segment in segments:
        text = (segment.text or "").strip()
        if not text:
            continue
        text_parts.append(text)
        output_segments.append({
            "start": round(float(segment.start), 2),
            "end": round(float(segment.end), 2),
            "text": text,
            "avg_logprob": round(float(getattr(segment, "avg_logprob", 0)), 4),
            "no_speech_prob": round(float(getattr(segment, "no_speech_prob", 0)), 4),
        })
    return {
        "caseId": row["case_id"],
        "advisor": row["advisor"],
        "section": row["section"],
        "sectionLabel": SECTION_LABELS.get(row["section"], row["section"]),
        "recordingNo": int(row["recording_no"]),
        "durationSeconds": int(float(row["duration_seconds"] or 0)),
        "localPath": row["local_path"],
        "audioUrl": "/" + row["local_path"].replace("\\", "/"),
        "language": getattr(info, "language", "zh"),
        "text": "".join(text_parts).strip(),
        "segments": output_segments,
        "model": "faster-whisper-large-v3-turbo",
        "status": "auto-transcribed-review-recommended",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, default=Path("assets/case-recordings/录音目录-2026-12-08.tsv"))
    parser.add_argument("--output", type=Path, default=Path("assets/case-cache/signing-case-transcripts.json"))
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise SystemExit("請先安裝 faster-whisper：" + str(exc)) from exc

    previous = {}
    if args.resume and args.output.is_file():
        previous = {
            item["localPath"]: item
            for item in json.loads(args.output.read_text(encoding="utf-8")).get("recordings", [])
            if item.get("status") == "auto-transcribed-review-recommended"
        }

    rows = read_index(args.index)
    if args.offset:
        rows = rows[args.offset:]
    if args.limit:
        rows = rows[:args.limit]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    model = WhisperModel(str(args.model), device=args.device, compute_type=args.compute_type)
    prompt = "繁體中文、普通話、粵語、香港保險、危疾、醫療、儲蓄、年金、保單、核保、理賠、簽單、需要分析、方案說明。"
    results = []
    for number, row in enumerate(rows, 1):
        path = row["local_path"]
        if path in previous:
            result = previous[path]
        else:
            result = transcribe(model, row, prompt)
        results.append(result)
        args.output.write_text(
            json.dumps({
                "generatedAt": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
                "model": "faster-whisper-large-v3-turbo",
                "languagePolicy": "zh; 保留普通話／粵語原音轉寫，未作無依據補寫。",
                "reviewNotice": "自動辨識稿；人名、產品名、數字及粵語口語仍應配合錄音覆核。",
                "count": len(results),
                "recordings": results,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"[{number}/{len(rows)}] {row['case_id']} {row['section']} {result['text'][:80]}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
