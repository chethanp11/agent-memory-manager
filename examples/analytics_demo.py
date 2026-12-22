"""Synthetic workflow: save results, resume another session, recover exact evidence."""
import json
from agent_memory import MemoryStore, Scope

with MemoryStore() as memory:
    first = Scope("example", "analyst", "report_agent", "run-1")
    second = Scope("example", "analyst", "report_agent", "run-2")
    memory.write(first, "revenue_definition", "Revenue excludes returns.",
                 kind="fact", source="synthetic:approved-definition",
                 durable=True, approved=True)
    evidence = memory.write(first, "revenue_result",
                            "quarter,revenue\nQ1,1200\nQ2,1350",
                            kind="evidence", source="synthetic:query-1",
                            durable=True, approved=True)
    memory.write(first,"scratch","Consider a chart.",kind="event",source="synthetic:run-1")
    pack = memory.retrieve_context(second,"revenue",budget=1000)
    print(json.dumps(json.loads(pack.text),indent=2))
    assert memory.get(second,evidence.id,version=evidence.version).text.endswith("Q2,1350")
    assert not memory.search(second,"scratch")
    print("Recovered exact evidence; isolated session-only scratch memory.")
