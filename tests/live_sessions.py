"""Opt-in real CLI check. Operates on a synthetic repository. Never run by test discovery."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".ai/tools"))
import forge_sessions as sessions
from forge_core import ForgeError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=sessions.PROVIDERS)
    parser.add_argument("--model", required=True)
    parser.add_argument("--transport", default="cli", choices=("cli", "acp"))
    args = parser.parse_args()
    settings = {"model": args.model, "effort": None if args.provider == "opencode" else "low",
                "transport": args.transport}
    with tempfile.TemporaryDirectory(prefix="forge-live-probe-") as directory:
        root = Path(directory)
        subprocess.run(["git", "init", "-q"], check=True, cwd=root)
        (root / "answer.txt").write_text("pending", encoding="utf-8")
        os.chdir(root)
        seen = set()
        try:
            for role, expected, task in (
                ("implementer", "IMPLEMENTED", "Change answer.txt from pending to exactly forty-two (one line)."),
                ("reviewer", "CLEAN", "Read answer.txt. Verify it contains exactly forty-two on one line.")
            ):
                report = sessions.invoke(root, args.provider, settings, role,
                        "Do only the specified local file task. Do not inspect other directories or use the network.",
                        {"instructions": task, "allowed_paths": ["answer.txt"]}, [expected], 180, lambda: False)
                if (report["outcome"] != expected or report["session_id"] in seen or
                        (root / "answer.txt").read_text(encoding="utf-8").strip() != "forty-two"):
                    raise ForgeError(f"{role}: unexpected outcome {report['outcome']} or file/session mismatch")
                seen.add(report["session_id"])
                print(args.provider, args.transport, role, expected, flush=True)
        finally:
            os.chdir(root.parent)


if __name__ == "__main__":
    try:
        main()
    except ForgeError as exc:
        sys.exit(str(exc))
