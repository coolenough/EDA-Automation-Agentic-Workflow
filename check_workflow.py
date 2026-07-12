import argparse
import sys
from pathlib import Path

from langchain_core.messages import HumanMessage

from agent.agent import app


def build_initial_state(csv_path: Path) -> dict:
    return {
        "messages": [
            HumanMessage(content=f"Analyze the dataset at {csv_path} and produce an EDA workflow summary.")
        ],
        "dataset_description": "",
        "dataset_path": str(csv_path),
        "Python_code": "",
        "code_review": "",
        "quality_check": False,
        "Code_description": "",
        "error_traceback": "",
        "execution_status": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the EDA agent workflow on a CSV file")
    parser.add_argument(
        "csv_path",
        nargs="?",
        default="test_data9.csv",
        help="Path to the CSV file to analyze (defaults to test_data9.csv in the current directory)",
    )
    args = parser.parse_args()

    csv_path = Path(args.csv_path).expanduser().resolve()
    if not csv_path.exists():
        print(f"CSV file not found: {csv_path}", file=sys.stderr)
        sys.exit(1)

    print(f"Running workflow on: {csv_path}")
    try:
        result = app.invoke(build_initial_state(csv_path), config={"recursion_limit": 50})
    except Exception as exc:
        print(f"Workflow failed: {exc}", file=sys.stderr)
        sys.exit(1)

    print("\nWorkflow completed.")
    messages = result.get("messages", [])
    if messages:
        print("\nFinal messages:")
        for idx, message in enumerate(messages, 1):
            content = getattr(message, "content", "")
            if isinstance(content, list):
                content = "\n".join(str(item) for item in content)
            print(f"\n[{idx}] {type(message).__name__}:\n{content}")
    else:
        print("No messages returned from the workflow.")


if __name__ == "__main__":
    main()
