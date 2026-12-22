import argparse
import json
from pathlib import Path
from .core import compare
from .fixtures import run_demo


def main():
    parser = argparse.ArgumentParser(description="Evaluate deterministic synthetic agent traces")
    parser.add_argument("--output", type=Path, default=Path("docs/results.json"))
    args = parser.parse_args()
    rows = run_demo()
    data = {"source": "synthetic scripted traces; not real LLM benchmark data", "summary": compare(rows), "rows": rows}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(data["summary"], indent=2))
    print(f"Saved {len(rows)} traces to {args.output}")


if __name__ == "__main__":
    main()
