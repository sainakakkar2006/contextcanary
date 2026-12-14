"""A Markdown report of one run: what the docs say next to what the traffic showed.

Canary values are fake, but the report masks them anyway (CC-CLP-…), so it
can be shared without handing anyone a value that would match a later run.
The evidence for each contradiction is the flow number in flows.jsonl, so the
full request stays in the run folder and out of the report.
"""

from datetime import date, timedelta

from contextcanary.claims import CONTRADICTS, lifecycle_gaps, unanswered_questions
from contextcanary.recheck import GRACE_DAYS


def mask(value):
    """CC-CLP-7K3M9Q2XW4HD becomes CC-CLP-…"""
    parts = value.split("-")
    return "-".join(parts[:2]) + "-…" if len(parts) == 3 else "…"


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def render(run, data, results, flow_count, not_placed=()):
    lines = [
        f"# {data['app']}: claims vs traffic",
        "",
        f"- Run: `{run['run_id']}` ({run['created_utc']}){', ' + run['note'] if run.get('note') else ''}",
        f"- Version tested: {data.get('tested_version', 'not recorded')}",
        f"- Flows recorded: {flow_count}",
    ]
    if not_placed:
        lines.append(f"- Places without a canary in this run: {', '.join(not_placed)}")
    lines += ["", "## Claims", "", "| Claim | The docs say | Read on | The traffic showed | Result |", "|---|---|---|---|---|"]
    for r in results:
        claim = r.claim
        says = f"[{_cell(claim['says'])}]({claim['doc_url']})"
        lines.append(f"| `{claim['id']}` | {says} | {claim['read_on']} | {_cell(r.detail)} | **{r.result}** |")

    contradictions = [r for r in results if r.result == CONTRADICTS]
    if contradictions:
        lines += ["", "## Evidence", ""]
        for r in contradictions:
            lines.append(f"`{r.claim['id']}`:")
            lines.append("")
            for f in r.evidence:
                m = f.match
                lines.append(
                    f"- flow #{f.n}, {f.kind} to {f.host}: {m.place} canary `{mask(m.value)}` in the {f.part} as {m.form} ({m.layer})"
                )
            lines.append("")
        if lines[-1] == "":
            lines.pop()

    open_questions = unanswered_questions(data)
    lines += ["", "## Questions the docs leave open", ""]
    if open_questions:
        lines.append("Each capability brings its own questions. These have no claim that answers them:")
        lines.append("")
        for capability, questions in open_questions.items():
            for question in questions:
                lines.append(f"- {capability}: {question}")
    else:
        lines.append("Every checklist question for the listed capabilities has an answer in the docs.")

    gaps = lifecycle_gaps(data)
    lines += ["", "## Data lifecycle", ""]
    if gaps:
        lines.append("The docs do not say where these steps happen. A supplier that cannot walk data through every step may not know about a cache or a log:")
        lines.append("")
        for step, what in gaps:
            lines.append(f"- {step} ({what})")
    else:
        lines.append("The docs cover every step from capture to deletion.")

    retention = data.get("retention", [])
    if retention:
        created = date.fromisoformat(run["created_utc"][:10])
        lines += ["", "## Retention claims to recheck", "", "| Claim | The docs say | Recheck on or after |", "|---|---|---|"]
        for claim in retention:
            due = created + timedelta(days=claim["ttl_days"] + GRACE_DAYS)
            says = f"[{_cell(claim['says'])}]({claim['doc_url']})"
            lines.append(f"| `{claim['id']}` | {says} | {due.isoformat()} |")
        lines += ["", f"Request the app's data export on that date and run `contextcanary recheck` on it ({GRACE_DAYS} days of slack after the stated time)."]
    return "\n".join(lines) + "\n"
