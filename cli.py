import argparse
import json
from pathlib import Path

from reporting.pipeline import PipelineConfig, ReportingPipeline


def main():
    parser = argparse.ArgumentParser(description="Validate, load and report on analytical records.")
    parser.add_argument("--source", required=True)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--sql-table", choices=["source_records"])
    args = parser.parse_args()
    try:
        result = ReportingPipeline().run(PipelineConfig(args.source, args.database, args.report, args.sql_table))
    except Exception as exc:
        parser.exit(1, f"Pipeline failed: {exc}\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
