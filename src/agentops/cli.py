from __future__ import annotations

import argparse
import asyncio
import json

from .config import get_settings
from .graph import MODES
from .service import Service


async def _ask(args) -> int:
    async with Service(get_settings()) as svc:
        out = await svc.ask(args.question, MODES[args.mode])
    if args.json:
        print(json.dumps(out, indent=2, default=str))
        return 0
    print(f"[{out['status']}] {out['message']}")
    for a in out["answers"]:
        print(f"\n{a['question']}\n  SQL ({a['attempts']} drafts): {a['sql']}")
        for c in a["caveats"]:
            print(f"  Check: {c}")
    if args.trace:
        print()
        for t in out["trace"]:
            print(f"  {t['start_ms']:8.1f} ms  {t['agent']:10} {t['detail'][:140]}")
    m = out["metrics"]
    kind = "estimated " if m["tokens"]["estimated"] else ""
    print(f"\n{m['latency_ms']:.0f} ms, {m['tokens']['input_tokens'] + m['tokens']['output_tokens']} {kind}tokens, "
          f"{m['tool_calls']} tool calls ({m['cache_hits']} cached)")
    return 0 if out["status"] != "failed" else 1


def main() -> None:
    p = argparse.ArgumentParser(prog="agentops")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ask", help="answer one question")
    a.add_argument("question")
    a.add_argument("--mode", choices=list(MODES), default="enhanced")
    a.add_argument("--trace", action="store_true")
    a.add_argument("--json", action="store_true")
    s = sub.add_parser("serve", help="run the API and demo page")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    args = p.parse_args()
    if args.cmd == "serve":
        import uvicorn
        uvicorn.run("agentops.api:create_app", factory=True, host=args.host, port=args.port)
    else:
        raise SystemExit(asyncio.run(_ask(args)))


if __name__ == "__main__":
    main()
