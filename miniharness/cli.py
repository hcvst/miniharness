import argparse
import os
import readline  # noqa: F401  (line editing + in-session history for input())

from . import agent, llm, session, ui


def main():
    parser = argparse.ArgumentParser(prog="miniharness", description="A tiny terminal coding agent.")
    parser.add_argument("--resume", nargs="?", const="", metavar="ID",
                        help="resume the latest session, or the given one")
    opts = parser.parse_args()
    cfg = llm.config()

    if opts.resume is None:
        state = {"sid": session.new_id(), "messages": []}
    else:
        sid, messages = session.load(opts.resume or None)
        state = {"sid": sid, "messages": messages}
    state.update(always=set(), cfg=cfg)
    for msg in session.repair(state["messages"]):
        agent.save(state, msg)

    print(ui.dim(f"miniharness · {cfg['model']} · {os.getcwd()} · session {state['sid']}"))
    if state["messages"]:
        print(ui.dim(session.recap(state["messages"])))

    while True:
        try:
            text = input(ui.prompt("> ")).strip()
        except KeyboardInterrupt:
            print()
            continue
        except EOFError:
            print()
            return
        if not text:
            continue
        if text == "/exit":
            return
        if text.startswith("/"):
            print(ui.dim("commands: /exit (or Ctrl-D) to quit"))
            continue
        try:
            agent.run_turn(state, text)
        except KeyboardInterrupt:  # safety net: Ctrl-C outside the handled phases
            print("\n" + ui.dim("[interrupted]"))
            for msg in session.repair(state["messages"]):
                agent.save(state, msg)
