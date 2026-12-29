"""Synthetic Clinical Data Quality Evidence Workbench (Python standard library)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import io
import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

SUBJECT_FIELDS = ("subject_id", "site_id", "baseline_date")
VISIT_FIELDS = ("subject_id", "site_id", "visit_code", "visit_date", "activity_score")
PLAN = {"BASE": (0, 0), "W2": (14, 2), "W4": (28, 3)}
PRIORITY = {"P1": 0, "P2": 1}


class InputError(ValueError):
    """Invalid source schema or report configuration."""


def parse_date(value):
    """Require ISO calendar dates, avoiding Python's permissive compact forms."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        result = date.fromisoformat(value)
        # Keep the fictional exercise within a reasonable synthetic calendar domain.
        return result if 1900 <= result.year <= 2099 else None
    except ValueError:
        return None


def load_table(text, fields, source):
    rows = []
    try:
        reader = csv.DictReader(io.StringIO(text), strict=True)
        if tuple(reader.fieldnames or ()) != fields:
            raise InputError(f"{source}: expected header {','.join(fields)} exactly.")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise InputError(f"{source}: malformed field count at CSV line {reader.line_num}.")
            rows.append((reader.line_num, {key: value.strip() for key, value in row.items()}))
    except csv.Error as exc:
        raise InputError(f"{source}: invalid CSV syntax.") from exc
    return rows


def valid_subject(value):
    return bool(re.fullmatch(r"S[0-9]{3}", value))


def valid_site(value):
    return bool(re.fullmatch(r"SITE-[A-Z]", value))


def add_issue(issues, code, priority, subject, visit, evidence, observation, proposal):
    """Create stable source-linked review candidates. No source mutation occurs."""
    identity = "|".join((code, subject, visit, *evidence))
    issues.append({
        "issue_id": "DQ-" + hashlib.sha256(identity.encode()).hexdigest()[:12].upper(),
        "rule_id": code,
        "priority": priority,
        "subject_id": subject,
        "visit_code": visit,
        "evidence": evidence,
        "observation": observation,
        "review_proposal": proposal,
        "status": "Proposed for human review",
    })


def analyze(subject_text, visit_text, as_of):
    """Return deterministic findings, coverage and source fingerprints."""
    if type(as_of) is not date or not 1900 <= as_of.year <= 2099:
        raise InputError("As-of date must be in the synthetic calendar range 1900–2099.")
    subject_rows = load_table(subject_text, SUBJECT_FIELDS, "subjects.csv")
    visit_rows = load_table(visit_text, VISIT_FIELDS, "visits.csv")
    issues = []
    registered = {}
    grouped_registry = defaultdict(list)

    for line, row in subject_rows:
        sid, site = row["subject_id"], row["site_id"]
        ev = [f"subjects.csv:{line}"]
        if not valid_subject(sid):
            add_issue(issues, "REG_ID", "P1", sid, "", ev, f"Malformed subject ID: {sid or '(missing)'}.", "Verify the synthetic registry ID and correct only after source review.")
            continue
        grouped_registry[sid].append((line, row))
        if not valid_site(site):
            add_issue(issues, "REG_SITE", "P1", sid, "", ev, f"Malformed site ID: {site or '(missing)'}.", "Verify the registry site assignment.")
        baseline = parse_date(row["baseline_date"])
        if baseline is None or baseline > as_of:
            add_issue(issues, "REG_BASELINE", "P1", sid, "BASE", ev, "Missing, invalid or future baseline date.", "Confirm the registry baseline date before calculating scheduled windows.")

    for sid, records in grouped_registry.items():
        if len(records) != 1:
            add_issue(issues, "REG_DUPLICATE", "P1", sid, "", [f"subjects.csv:{line}" for line, _ in records], f"{len(records)} registry records for one subject.", "Reconcile source registry rows; do not make automated merges.")
            continue
        line, row = records[0]
        baseline = parse_date(row["baseline_date"])
        if valid_site(row["site_id"]) and baseline is not None and baseline <= as_of:
            registered[sid] = (line, row["site_id"], baseline)

    keys = defaultdict(list)
    for line, row in visit_rows:
        sid, site, visit = row["subject_id"], row["site_id"], row["visit_code"]
        ev = [f"visits.csv:{line}"]
        known = sid in registered
        if not valid_subject(sid):
            add_issue(issues, "VISIT_ID", "P1", sid, visit, ev, f"Malformed subject ID: {sid or '(missing)'}.", "Verify the source subject identifier.")
        elif not known:
            add_issue(issues, "VISIT_REGISTRY", "P1", sid, visit, ev, "Subject not present in the usable registry or registry record is ambiguous.", "Reconcile this visit with registry evidence.")
        if not valid_site(site):
            add_issue(issues, "VISIT_SITE", "P1", sid, visit, ev, f"Malformed site ID: {site or '(missing)'}.", "Confirm the source site ID.")
        elif known and site != registered[sid][1]:
            add_issue(issues, "SITE_MISMATCH", "P1", sid, visit, [*ev, f"subjects.csv:{registered[sid][0]}"], f"Visit site {site} differs from registry site {registered[sid][1]}.", "Reconcile visit and registry site values.")

        if visit not in PLAN:
            add_issue(issues, "VISIT_CODE", "P2", sid, visit, ev, f"Unexpected planned visit code: {visit or '(missing)'}.", "Review whether this record refers to a planned or separately tracked visit.")
        if known and visit in PLAN:
            # Presence means a record exists, not that it is valid or completed.
            keys[(sid, visit)].append(line)

        actual = parse_date(row["visit_date"])
        if actual is None:
            add_issue(issues, "DATE_INVALID", "P1", sid, visit, ev, f"Missing or invalid ISO date: {row['visit_date'] or '(missing)'}.", "Verify the source date; do not infer missing dates.")
        elif actual > as_of:
            add_issue(issues, "DATE_FUTURE", "P1", sid, visit, ev, f"Record date is after the as-of date {as_of.isoformat()}.", "Confirm whether this is a planned event or an incorrect date.")
        elif known and visit in PLAN:
            expected_day, tolerance = PLAN[visit]
            elapsed = (actual - registered[sid][2]).days
            if not expected_day - tolerance <= elapsed <= expected_day + tolerance:
                add_issue(issues, "WINDOW", "P2", sid, visit, [*ev, f"subjects.csv:{registered[sid][0]}"], f"Recorded day {elapsed}; synthetic window {expected_day - tolerance} to {expected_day + tolerance}.", "Review the visit date and synthetic schedule; no automatic deviation classification.")

        score = row["activity_score"]
        if not re.fullmatch(r"[0-9]", score) and score != "10":
            add_issue(issues, "VALUE_RANGE", "P2", sid, visit, ev, f"Fictional activity score must be an integer 0–10; observed {score or '(missing)'}.", "Verify transcription or missing value with the synthetic source.")

    for (sid, visit), lines in keys.items():
        if len(lines) > 1:
            add_issue(issues, "DUPLICATE_VISIT", "P1", sid, visit, [f"visits.csv:{line}" for line in lines], f"{len(lines)} records share the subject/visit key.", "Compare source records; retain both until a reviewer confirms reconciliation.")

    due = 0
    missing = 0
    pending = 0
    for sid, (line, _, baseline) in registered.items():
        for visit, (expected_day, tolerance) in PLAN.items():
            window_end = baseline + timedelta(days=expected_day + tolerance)
            if as_of <= window_end:
                pending += 1
                continue
            due += 1
            if not keys.get((sid, visit)):
                missing += 1
                add_issue(issues, "MISSING_VISIT", "P1", sid, visit, [f"subjects.csv:{line}", f"plan:{visit}"], f"No corresponding record; synthetic window closed {window_end.isoformat()}.", "Check whether the planned visit record is absent or not yet entered.")

    issues.sort(key=lambda i: (PRIORITY[i["priority"]], i["rule_id"], i["subject_id"], i["visit_code"], i["issue_id"]))
    return {
        "as_of": as_of.isoformat(),
        "sources": {
            "subjects.csv": hashlib.sha256(subject_text.encode()).hexdigest(),
            "visits.csv": hashlib.sha256(visit_text.encode()).hexdigest(),
        },
        "metrics": {
            "registry_rows": len(subject_rows),
            "usable_subjects": len(registered),
            "visit_rows": len(visit_rows),
            "eligible_closed_windows": due,
            "missing_closed_windows": missing,
            "open_or_future_windows": pending,
            "findings": len(issues),
            "p1": sum(i["priority"] == "P1" for i in issues),
            "p2": sum(i["priority"] == "P2" for i in issues),
        },
        "issues": issues,
    }


def render_report(result):
    """Escape every source-derived value and render a self-contained HTML report."""
    esc = lambda value: html.escape(str(value), quote=True)
    metrics = result["metrics"]
    counts = Counter(issue["rule_id"] for issue in result["issues"])
    rows = []
    for issue in result["issues"]:
        rows.append(
            "<tr>"
            f"<td><span class='badge {esc(issue['priority'].lower())}'>{esc(issue['priority'])}</span></td>"
            f"<td><strong>{esc(issue['rule_id'])}</strong><br><span class='id'>{esc(issue['issue_id'])}</span></td>"
            f"<td>{esc(issue['subject_id'] or '—')}<br>{esc(issue['visit_code'] or '—')}</td>"
            f"<td>{esc(issue['observation'])}<br><span class='evidence'>{esc(', '.join(issue['evidence']))}</span></td>"
            f"<td>{esc(issue['review_proposal'])}<br><span class='status'>{esc(issue['status'])}</span></td>"
            "</tr>"
        )
    if not rows:
        rows.append("<tr><td colspan='5'>No findings under the implemented synthetic rules.</td></tr>")
    rule_rows = "".join(
        f"<li><span>{esc(rule)}</span><strong>{count}</strong></li>"
        for rule, count in sorted(counts.items())
    ) or "<li>No findings</li>"
    cards = [
        ("Findings", metrics["findings"], "Review candidates, not decisions"),
        ("P1 priority", metrics["p1"], "Source reconciliation first"),
        ("Missing records", metrics["missing_closed_windows"], "Closed-window gaps only"),
        ("Registry / visits", f"{metrics['registry_rows']} / {metrics['visit_rows']}", "Synthetic source rows"),
    ]
    card_html = "".join(f"<div class='card'><span>{esc(label)}</span><strong>{esc(number)}</strong><small>{esc(note)}</small></div>" for label, number, note in cards)
    plan_rows = "".join(f"<li>{esc(visit)}: synthetic day {day} ± {window}</li>" for visit, (day, window) in PLAN.items())
    sources = "".join(f"<li>{esc(name)} <code>{esc(fingerprint)}</code></li>" for name, fingerprint in result["sources"].items())
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Clinical Data Quality Evidence Workbench | Synthetic report</title>
<style>
:root{{--ink:#1c3135;--muted:#52666c;--paper:#f7f8f6;--line:#cbd7d6;--accent:#17645e}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 system-ui,sans-serif}}main{{max-width:1260px;margin:auto;padding:36px 24px 64px}}
header{{border-top:5px solid var(--accent);padding:24px 0 16px}}.eyebrow{{font-size:.75rem;letter-spacing:.13em;text-transform:uppercase;font-weight:700;color:var(--accent)}}
h1{{font:700 clamp(2rem,4vw,3rem)/1.12 Georgia,serif;margin:12px 0;max-width:850px}}h2{{font-size:1.35rem;margin:32px 0 12px}}p{{max-width:850px}}.muted,small,.evidence,.status{{color:var(--muted)}}.banner{{background:#e8f1ed;border-left:4px solid var(--accent);padding:14px 18px;font-size:.94rem}}
.cards{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin:24px 0}}.card{{border:1px solid var(--line);background:#fff;padding:16px;min-width:0}}.card span{{display:block;font-weight:650;font-size:.87rem}}.card strong{{display:block;font-size:2.1rem;line-height:1.15;padding:6px 0}}.card small{{display:block;font-size:.81rem}}
.layout{{display:grid;grid-template-columns:2fr 1fr;gap:24px}}section{{min-width:0}}.rules{{padding:0;list-style:none;border-top:1px solid var(--line)}}.rules li{{display:flex;justify-content:space-between;padding:8px 0;border-bottom:1px solid var(--line)}}.table-wrap{{overflow-x:auto;background:white;border:1px solid var(--line)}}table{{width:100%;border-collapse:collapse;min-width:800px;font-size:.86rem}}caption{{text-align:left;padding:14px}}th{{text-align:left;background:#e5efeb;padding:11px;vertical-align:top}}td{{padding:12px 11px;vertical-align:top;border-bottom:1px solid var(--line)}}tbody tr:last-child td{{border-bottom:0}}.id,.evidence{{font-size:.75rem;overflow-wrap:anywhere}}.badge{{font-weight:750;border:1px solid currentColor;padding:2px 6px;border-radius:3px;white-space:nowrap}}.p1{{color:#8e352e;background:#fff0eb}}.p2{{color:#795019;background:#fff8df}}.status{{font-size:.77rem}}code{{overflow-wrap:anywhere;font-size:.76rem}}footer{{border-top:1px solid var(--line);margin-top:42px;padding-top:12px;font-size:.84rem;color:var(--muted)}} @media(max-width:850px){{.cards{{grid-template-columns:repeat(2,minmax(0,1fr))}}.layout{{grid-template-columns:1fr}}}} @media(max-width:470px){{main{{padding:20px 14px}}.cards{{gap:8px}}.card{{padding:12px}}.card strong{{font-size:1.75rem}}}}
</style></head>
<body><main><header><div class="eyebrow">Operational evidence / prototype</div><h1>Clinical data quality<br>evidence workbench</h1>
<p class="muted">Synthetic trial-operations example · As of {esc(result['as_of'])} · Deterministic, review-only rules</p></header>
<p class="banner"><strong>Demonstration only:</strong> entirely fabricated subject, site and visit records. Priority denotes reviewer ordering, not clinical urgency. No clinical advice, automatic decisions, corrections, or regulated validation.</p>
<div class="cards">{card_html}</div>
<div class="layout"><section><h2>Coverage and assumptions</h2><p>{metrics['usable_subjects']} usable synthetic subjects; {metrics['eligible_closed_windows']} closed visit windows, {metrics['open_or_future_windows']} open or future windows. A record counts as present even when it contains other findings. Missing records are counted only after the configured window has closed.</p><ul>{plan_rows}</ul><p class="muted">Activity score is an arbitrary fictional integer from 0 to 10, not a medical measurement or endpoint.</p></section><section><h2>Findings by rule</h2><ul class="rules">{rule_rows}</ul></section></div>
<section><h2>Evidence and proposed review queue</h2><p class="muted">Source references are CSV record-ending line numbers. Stable issue IDs link each finding to its evidence; no records were changed.</p><div class="table-wrap"><table><caption>Review candidates: {metrics['findings']} total, sorted by priority and rule</caption><thead><tr><th scope="col">Priority</th><th scope="col">Rule / evidence ID</th><th scope="col">Subject / visit</th><th scope="col">Observation and source</th><th scope="col">Proposed reviewer action</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div></section>
<section><h2>Input integrity fingerprints</h2><p>SHA-256 of decoded input text (line endings normalized when read from files). Compare these with the run's decoded inputs.</p><ul>{sources}</ul></section>
<footer>Original AI-assisted portfolio prototype · Python standard library · Synthetic fixtures · Human review only.</footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subjects", default="fixtures/subjects.csv")
    parser.add_argument("--visits", default="fixtures/visits.csv")
    parser.add_argument("--as-of", default="2026-02-10")
    parser.add_argument("--html", default="demo/report.html")
    parser.add_argument("--json", dest="json_path", default="demo/findings.json")
    args = parser.parse_args(argv)
    as_of = parse_date(args.as_of)
    if as_of is None:
        parser.error("--as-of must be an ISO date in the range 1900–2099.")
    try:
        subjects = Path(args.subjects).read_text(encoding="utf-8")
        visits = Path(args.visits).read_text(encoding="utf-8")
        result = analyze(subjects, visits, as_of)
        html_path, json_path = Path(args.html), Path(args.json_path)
        if html_path.resolve() == json_path.resolve() or any(
            output.resolve() == Path(source).resolve()
            for output in (html_path, json_path)
            for source in (args.subjects, args.visits)
        ):
            raise InputError("Output paths must be different and cannot overwrite inputs.")
        html_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_text(render_report(result), encoding="utf-8")
        json_path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except (OSError, UnicodeError, InputError) as exc:
        parser.error(str(exc))
    print(json.dumps(result["metrics"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
