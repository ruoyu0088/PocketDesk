"""PocketDesk Desktop Studio launcher (Dear ImGui / imgui-bundle)."""

from __future__ import annotations

import argparse
import os
import sys

PC_DIR = os.path.dirname(os.path.abspath(__file__))
if PC_DIR not in sys.path:
    sys.path.insert(0, PC_DIR)


def main() -> None:
    parser = argparse.ArgumentParser(description="PocketDesk Desktop Studio (imgui-bundle)")
    parser.add_argument(
        "--no-server",
        action="store_true",
        help="Do not start the embedded HTTP/UDP server on port 5789",
    )
    args = parser.parse_args()

    from imgui_app.app import run_desktop_app

    run_desktop_app(start_server=not args.no_server)


if __name__ == "__main__":
    main()
