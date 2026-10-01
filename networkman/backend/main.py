from fastapi import FastAPI

from networkman.db import get_session, select_flows

app = FastAPI()


@app.get("/flows")
def get_flows() -> dict[str, list[dict[str, object]]]:
    with get_session() as session:
        flows = select_flows(session)
        serialized_flows: list[dict[str, object]] = []
        for flow in flows:
            flow_data = flow.model_dump()
            flow_data["bidirectional_first_seen"] = (
                flow.bidirectional_first_seen.isoformat(timespec="milliseconds")
            )
            flow_data["bidirectional_last_seen"] = (
                flow.bidirectional_last_seen.isoformat(timespec="milliseconds")
            )
            serialized_flows.append(flow_data)
    return {"flows": serialized_flows}
