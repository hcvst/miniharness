import os
import sys

COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def color(s, code):
    return f"\033[{code}m{s}\033[0m" if COLOR else s


def dim(s):
    return color(s, "2")


def bold(s):
    return color(s, "1")


def short_args(name, args):
    if name == "bash":
        lines = str(args.get("command", "")).splitlines() or [""]
        return lines[0] + (" …" if len(lines) > 1 else "")
    if name == "read":
        off = args.get("offset", 1)
        return f"{args.get('path')}:{off}-{off + args.get('limit', 2000) - 1}"
    return str(args.get("path", ""))


def show_tool_call(name, args):
    print(color("⏺ ", "32") + bold(f"{name}({short_args(name, args)})"))


def show_result(text, n=10):
    lines = text.splitlines()
    for line in lines[:n]:
        print(dim("  " + line))
    if len(lines) > n:
        print(dim(f"  … ({len(lines) - n} more lines)"))


def prompt(s):
    """Bold prompt for input(); \\001/\\002 tell readline the escapes have zero width."""
    return f"\001\033[1m\002{s}\001\033[0m\002" if COLOR else s
