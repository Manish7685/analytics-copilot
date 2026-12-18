"""Copy stored run evidence to docs/evidence/ with Olist result rows removed.

The Olist dataset is CC BY-NC-SA and data/ is never committed, so result rows (which can carry
order and customer ids) are replaced by their row count. Everything the report tables use
(per-question correctness, SQL, status, token and cost fields, latency) is kept.
Usage: python eval/scripts/export_evidence.py
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC, DST = ROOT / "results" / "runs", ROOT / "docs" / "evidence"
SPLITS = ("test", "adversarial")  # dev runs predate the scoring fixes: not evidence


def strip(line: str) -> str:
    rec = json.loads(line)
    res = rec.get("result")
    if isinstance(res, dict) and "rows" in res:
        res["row_count"] = len(res.pop("rows"))
    return json.dumps(rec, ensure_ascii=False)


def main() -> None:
    for split in SPLITS:
        out = DST / split
        out.mkdir(parents=True, exist_ok=True)
        for f in (SRC / split).iterdir():
            if f.suffix == ".jsonl":
                lines = f.read_text(encoding="utf-8").splitlines()
                (out / f.name).write_text(
                    "\n".join(strip(x) for x in lines if x) + "\n", encoding="utf-8", newline="\n"
                )
            elif f.suffix == ".json":
                text = f.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n") + "\n"
                (out / f.name).write_text(text, encoding="utf-8", newline="\n")
            else:
                shutil.copy2(f, out / f.name)
    print(f"wrote {DST}")


if __name__ == "__main__":
    main()
