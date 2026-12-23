import json
from pathlib import Path

from graph.runner import IncidentRunner


def evaluate(dataset_path: Path, auto_approve: bool = True) -> dict:
    runner = IncidentRunner()
    rows = [json.loads(line) for line in dataset_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    total = len(rows)
    keyword_hits = 0
    approval_matches = 0
    steps_sum = 0

    for row in rows:
        state = runner.create_session(row["query"], max_steps=row.get("max_steps", 5))
        triggered_approval = False

        for ev in runner.stream_run(state["incident_id"]):
            if ev.event == "approval_required":
                triggered_approval = True
                runner.approve_session(state["incident_id"], approved=auto_approve)
                for ev2 in runner.stream_run(state["incident_id"]):
                    pass
                break

        final_state = runner.sessions[state["incident_id"]]
        report = final_state["final_report"] or ""
        evidence_blob = report + "\n" + "\n".join(final_state["evidence"])

        if all(k in evidence_blob for k in row["expected_keywords"]):
            keyword_hits += 1
        if triggered_approval == row["expect_approval"]:
            approval_matches += 1
        steps_sum += final_state["step"]

    return {
        "samples": total,
        "evidence_recall": round(keyword_hits / max(total, 1), 3),
        "approval_accuracy": round(approval_matches / max(total, 1), 3),
        "avg_steps": round(steps_sum / max(total, 1), 2),
    }


if __name__ == "__main__":
    metrics = evaluate(Path(__file__).with_name("dataset.jsonl"))
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
