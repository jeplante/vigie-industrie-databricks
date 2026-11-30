from __future__ import annotations

import argparse
import json
from pyspark.sql import SparkSession
from vigie_databricks.editorial_news import load_editorial_news


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources-path", required=True)
    parser.add_argument("--target", default="workspace.vigie.editorial_news")
    parser.add_argument("--dry-run", choices=["true", "false"], default="true")
    parser.add_argument("--max-articles", type=int, default=15)
    parser.add_argument("--lookback-days", type=int, default=365)
    parser.add_argument("--minimum-sources", type=int, default=2)
    args = parser.parse_args()
    result = load_editorial_news(
        SparkSession.builder.getOrCreate(), args.sources_path, args.target,
        dry_run=args.dry_run == "true", max_articles=args.max_articles,
        lookback_days=args.lookback_days, minimum_sources=args.minimum_sources,
    )
    print(json.dumps(result, default=str, sort_keys=True))
    if result["sources_succeeded"] < args.minimum_sources:
        # Nothing was written (see load_editorial_news): the last published articles stay served.
        raise ValueError("insufficient editorial news sources; last published articles are kept")


if __name__ == "__main__":
    main()
