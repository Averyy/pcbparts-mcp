import argparse
import os
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]


class FreshFiles(StaticFiles):
    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def preview(db, port):
    os.environ["JLCPCB_DB_PATH"] = str(db.resolve())
    from build_site import build

    from pcbparts_mcp.catalog_web import history_route, search_route, usage_route
    from pcbparts_mcp.server import jlc_search

    output = ROOT / "output/site/parts"
    build(db, ROOT / "data/part_observations.json", output)
    app = Starlette(
        routes=[
            search_route(jlc_search),
            history_route(),
            usage_route(),
            Mount("/parts", app=FreshFiles(directory=output, html=True)),
            Mount("/", app=FreshFiles(directory=ROOT / "landing", html=True)),
        ]
    )
    print(f"Catalog preview at http://127.0.0.1:{port}/parts/")
    uvicorn.run(app, host="127.0.0.1", port=port, access_log=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=ROOT / "data/components.db")
    parser.add_argument("--port", type=int, default=4321)
    args = parser.parse_args()
    preview(args.db, args.port)
