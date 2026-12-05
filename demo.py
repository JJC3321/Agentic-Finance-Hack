import argparse
import os
import webbrowser
from threading import Thread
from uuid import uuid4

import uvicorn

from seed.demo import seed
from seed.vector_index import ensure_vector_index


def use_fresh_database() -> str | None:
    if not os.getenv("MONGODB_URI"):
        return None
    name = f"ar_siege_demo_{uuid4().hex}"
    os.environ["MONGODB_DATABASE"] = name
    return name


class DemoServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started:
            host = "127.0.0.1" if self.config.host in {"0.0.0.0", "::"} else self.config.host
            if ":" in host:
                host = f"[{host}]"
            url = f"http://{host}:{self.config.port}/"
            print(f"AR Siege live demo: {url}", flush=True)
            Thread(target=webbrowser.open, args=(url,), daemon=True).start()


def main() -> None:
    parser = argparse.ArgumentParser(description="Start a fresh, seeded AR Siege demo.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    database = use_fresh_database()
    if database:
        print(f"Fresh Atlas demo database: {database}", flush=True)
        seed()
        print(f"Atlas vector index requested: {ensure_vector_index()} (Atlas builds it asynchronously).", flush=True)
    config = uvicorn.Config("app:app", host=args.host, port=args.port, proxy_headers=False)
    DemoServer(config).run()


if __name__ == "__main__":
    main()
