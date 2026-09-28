from contextlib import closing
from typing import Any

from fastapi import FastAPI

from networkman.db import get_connection, select_flows

app = FastAPI()


@app.get("/flows")
def get_flows() -> dict[str, list[dict[str, Any]]]:
    with closing(get_connection()) as conn:
        flows = select_flows(conn)
        return {"flows": flows.to_dicts()}
