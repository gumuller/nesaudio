"""
NESAUDIO - Main entry point
"""

import sys

from .cli import main as cli_main


def main():
    """Console entry point for NESAUDIO application."""
    raise SystemExit(cli_main(sys.argv[1:]))


if __name__ == "__main__":
    main()
