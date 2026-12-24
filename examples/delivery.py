"""A synthetic two-session handoff. Run after installing the package."""
import json

from agent_memory import MemoryStore, Scope, SessionMemory


def run():
    monday = Scope("bank", "client-7", "card", "mon")
    thursday = Scope("bank", "client-7", "card", "thu")
    stranger = Scope("bank", "client-8", "card", "thu")
    # A controlled clock makes the serialized timestamps repeatable for this fixture.
    now = 1800000000.0
    with MemoryStore(clock=lambda: now) as store:
        task = SessionMemory(store, monday)
        note = task.append("Branch pickup for card C42 only.", source="request:42")
        first = task.checkpoint("eta", "Card due at 8 am.",
                                source="dispatch:1", expected_version=0)
        latest = task.checkpoint("eta", "Card due at 9 am.",
                                 source="dispatch:2", expected_version=first.version)
        original = store.get(monday, latest.id, version=1)
        assert original.text == "Card due at 8 am."
        now += 1
        preference = task.append("Text for card updates.", source="profile:opt-in")

        print("ETA history:", original.text, "->", latest.text)
        for budget in (2, 256, 512, 1024):
            packet = task.recall("card", budget=budget)
            assert packet.units <= budget
            print([row["text"] for row in json.loads(packet.text)])
            print(budget, "bytes:", packet.units, "used,",
                  len(packet.included), "included,", len(packet.omitted), "omitted")
        # The caller has verified a separate, explicit opt-in for this sentence.
        saved = task.promote(preference.id, "notify", approved=True, ttl_seconds=86400 * 30)
        assert saved.id != preference.id
        task.end()
        assert store.get(monday, note.id) is None
        assert store.get(monday, latest.id, version=1) is None

        now += 3 * 86400
        next_task = SessionMemory(store, thursday)
        packet = next_task.recall("card", budget=1024)
        assert packet.included == ((saved.id, saved.version),)
        print("Next task:", saved.text)
        other = SessionMemory(store, stranger)
        assert other.recall("card", budget=1024).text == "[]"
        print("Different owner: []")
        next_task.end()
        other.end()


if __name__ == "__main__":
    run()
