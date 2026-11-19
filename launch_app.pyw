"""The amazon_agent shortcut runs this file: it opens the control panel in its own window.

The shortcut starts it with .venv\\Scripts\\pythonw.exe, which has no console window. So if something goes wrong
before the agent's own error handling is ready (a missing file or package, say), a message box tells you what
happened, instead of nothing happening at all.

Same as typing:  agent.bat app
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TITLE = "amazon_agent"
REPAIR = "Run the amazon_agent Setup again to repair it. Your products and settings are kept."


def show_error(text):
    """A message box on Windows (pythonw has no console); the text also goes to stderr when there is one."""
    try:
        if sys.stderr is not None:
            sys.stderr.write(text + "\n")
    except (OSError, ValueError):
        pass
    # AMAZON_AGENT_NO_MESSAGEBOX=1 (tests, GitHub's Windows checks): a box nobody can click OK on would wait forever.
    if sys.platform == "win32" and os.environ.get("AMAZON_AGENT_NO_MESSAGEBOX") != "1":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x10 | 0x10000 | 0x40000)  # error icon, in front
        except Exception:
            pass


def main():
    # The agent's code is next to this file: look there first, whatever folder Windows started us in.
    if not sys.path or os.path.normcase(os.path.abspath(sys.path[0] or os.curdir)) != os.path.normcase(HERE):
        sys.path.insert(0, HERE)
    try:
        from amazon_agent.cli import main as agent_main
    except Exception as exc:
        show_error(f"amazon_agent could not start: some of its files are missing or damaged.\n\n"
                   f"{type(exc).__name__}: {exc}\n\n{REPAIR}")
        return 1
    try:
        return agent_main(["app"])
    except SystemExit:
        raise
    except BaseException as exc:      # the agent reports its own errors; this is the last safety net
        show_error(f"amazon_agent stopped unexpectedly.\n\n{type(exc).__name__}: {exc}\n\n{REPAIR}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
