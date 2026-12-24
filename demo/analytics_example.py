"""Synthetic workflow: save results, resume another session, recover exact evidence."""
import json
from agent_memory import MemoryStore, Scope

with MemoryStore() as memory:
    first = Scope("example", "claims_reviewer", "claims_agent", "run-1")
    second = Scope("example", "claims_reviewer", "claims_agent", "run-2")
    memory.write(first, "claims_definition", "Count each new claim once, even if it reopens.",
                 kind="fact", source="synthetic:approved-definition",
                 durable=True, approved=True)
    evidence = memory.write(first, "claims_result",
                            "quarter,claims\nQ1,1200\nQ2,1350",
                            kind="evidence", source="synthetic:query-1",
                            durable=True, approved=True)
    memory.write(first,"scratch","Check for reopened claims.",kind="event",source="synthetic:run-1")
    pack = memory.retrieve_context(second,"claims",budget=1000)
    print(json.dumps(json.loads(pack.text),indent=2))
    assert memory.get(second,evidence.id,version=evidence.version).text.endswith("Q2,1350")
    assert not memory.search(second,"scratch")
    print("Recovered exact evidence; isolated session-only scratch memory.")
