from sqlmodel import Session, select

from .models import Flow


def insert_flow(session: Session, **flow_data: object) -> Flow:
    """Insert and return a flow."""
    flow = Flow.model_validate(flow_data)
    session.add(flow)
    session.commit()
    session.refresh(flow)
    return flow


def select_flows(session: Session) -> list[Flow]:
    """Return all flows as SQLModel instances."""
    return list(session.exec(select(Flow)).all())
