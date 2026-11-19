import json
from pathlib import Path

from neareast_data.release import validateRelease


def main():
    root = Path(__file__).resolve().parents[1]
    try:
        report = validateRelease(root)
    except (ValueError, KeyError, OSError) as exception:
        raise SystemExit(f"Release rejected: {exception}") from None
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
