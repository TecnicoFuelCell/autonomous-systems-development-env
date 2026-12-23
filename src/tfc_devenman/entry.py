"""Entry point of the downloaded app: the desktop app, or the `tfc` command.

`tfc-devenman` opens the app; `tfc-devenman cli <command>` (what ~/.local/bin/tfc runs)
is the command line. Both share one bundle, so no Python install is needed.
"""

from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    from tfc_devenman.install import restore_environment

    restore_environment(("LD_LIBRARY_PATH",))
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["cli"] or Path(sys.argv[0]).name == "tfc":
        from tfc_devenman.cli import main as cli_main

        return cli_main(args[1:] if args[:1] == ["cli"] else args)
    from tfc_devenman.gui.main import main as gui_main

    return gui_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
