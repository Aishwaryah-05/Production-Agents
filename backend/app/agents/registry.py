from .monitoring_agent import AGENT as MONITORING
from .oee_agent import AGENT as OEE
from .planning_agent import AGENT as PLANNING

AGENTS = {a.key: a for a in (PLANNING, MONITORING, OEE)}


def get_agent(key: str):
    if key not in AGENTS:
        raise KeyError(f"Unknown agent '{key}'. Use one of {list(AGENTS)}")
    return AGENTS[key]
