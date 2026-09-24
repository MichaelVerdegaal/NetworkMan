from fastapi import FastAPI

from networkman.db import get_connection, select_flows

app = FastAPI()


@app.get("/flows")
async def root():
    conn = get_connection()
    flows = select_flows(conn)
    return {"flows": flows}
