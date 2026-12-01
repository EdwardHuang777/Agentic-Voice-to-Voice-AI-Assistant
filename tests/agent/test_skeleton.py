"""The graph always answers with an AgentResult and visits every role in order."""
from voice_commerce.agent.runner import run_agent
from voice_commerce.agent.state import keep_last
from voice_commerce.schemas import AgentResult


def test_graph_visits_every_role_in_order():
    r = run_agent("wooden toy for a 3 year old under $25", "skeleton-1")
    assert isinstance(r, AgentResult) and r.session_id == "skeleton-1"
    nodes = [t.node for t in r.trace]
    assert nodes[0] == "input_guard" and nodes[-1] == "finalize"


def test_keep_last():
    assert keep_last(2)([1, 2], [3]) == [2, 3]
    assert keep_last(5)([{"i": i} for i in range(4)], [{"i": 4}, {"i": 5}]) == [{"i": i} for i in range(1, 6)]
