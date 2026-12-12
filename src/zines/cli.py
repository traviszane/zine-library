"""Command line: zines <command>.

  zines collect            find and catalog zines on the Internet Archive
  zines daily              read + translate zines until the daily Gemini cap
  zines health             is the pipeline still producing zines? (exit 1 if not)
  zines summary [--base B] weekly pull request body for zines not yet on branch B
  zines build              build the static site + JSON feed into _site/
  zines serve [--port N]   serve _site/ locally
"""

from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="zines")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("collect")
    sub.add_parser("daily")
    sub.add_parser("health")
    s = sub.add_parser("summary")
    s.add_argument("--base", default="origin/main")
    s.add_argument("--out")
    b = sub.add_parser("build")
    b.add_argument("--preview", action="store_true", help="local review only: include held zines")
    v = sub.add_parser("serve")
    v.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    if args.cmd == "collect":
        from . import collect

        result = collect.run()
        print(json.dumps({k: v for k, v in result.items() if k != "flagged_for_review"}, indent=2, ensure_ascii=False))
        print(f"flagged for review: {len(result['flagged_for_review'])}")
    elif args.cmd == "daily":
        from . import daily

        print(json.dumps(daily.run(), indent=2, ensure_ascii=False))
    elif args.cmd == "health":
        from . import health
        return health.main()
    elif args.cmd == "summary":
        from . import weekly

        body = weekly.summary_from_git(args.base)
        if args.out:
            open(args.out, "w").write(body)
        else:
            print(body)
    elif args.cmd == "build":
        from . import site

        print(json.dumps(site.build(include_held=args.preview), indent=2, ensure_ascii=False))
    elif args.cmd == "serve":
        import http.server

        from .config import load_config

        root = load_config().path("site_out")

        class NoCacheHandler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **kw):
                super().__init__(*a, directory=str(root), **kw)

            def end_headers(self):
                self.send_header("Cache-Control", "no-store")
                super().end_headers()

        print(f"Serving {root} at http://localhost:{args.port}/")
        http.server.ThreadingHTTPServer(("127.0.0.1", args.port), NoCacheHandler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
