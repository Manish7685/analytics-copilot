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
# COP-6: runs with the Olist-adapted small model (olist_q4_k_m); dev is kept because the
# S3 threshold for these runs was tuned on it.
OLIST_SRC, OLIST_DST = ROOT / "results" / "runs-olist", DST / "olist"


def strip(line: str) -> str:
    rec = json.loads(line)
    res = rec.get("result")
    if isinstance(res, dict) and "rows" in res:
        res["row_count"] = len(res.pop("rows"))
    return json.dumps(rec, ensure_ascii=False)


def copy_dir(src: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for f in src.iterdir():
        if f.is_dir():
            continue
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


def main() -> None:
    for split in SPLITS:
        copy_dir(SRC / split, DST / split)
    if OLIST_SRC.exists():
        copy_dir(OLIST_SRC, OLIST_DST)
        for split in ("dev", "test"):
            copy_dir(OLIST_SRC / split, OLIST_DST / split)
    print(f"wrote {DST}")


if __name__ == "__main__":
    main()
