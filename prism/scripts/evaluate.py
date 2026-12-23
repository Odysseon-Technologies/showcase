"""Score the real extraction against the answer sheets in fixtures/truth.

    prism evaluate            prints the scores
    prism evaluate --write    also saves docs/evaluation-results.json

Definitions
  correct   the normalised value equals the answer (numbers compared as Decimal)
  empty     PRISM left the field unresolved instead of guessing
  wrong     PRISM returned a different value
  silent    a wrong value on a document that was NOT sent to a person for review
  evidence  same page, and the highlighted box contains the centre of the true location
Line items are aligned by their order in the document.

"dev" documents were used while the rules were written. "held_out" documents were made afterwards.
The simple method (baseline.py) is scored on the same answers, to show what PRISM adds.

Matching: every readable invoice with a known answer is compared with the orders and receipts that PRISM
itself read from the other samples and from fixtures/procurement. Each invoice is judged on its own.
"""

import json
import math
import platform
import statistics
import sys
import time
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))
sys.path.insert(0, str(ROOT / "scripts"))

from app.domain.imports import read_csv  # noqa: E402
from app.domain.matching import Rules, invoice_from, match, order_from, receipt_from  # noqa: E402
from app.domain.schemas import all_schemas  # noqa: E402
from app.domain.validation import Value, check  # noqa: E402
from app.pipeline.understand import understand  # noqa: E402
from baseline import read_simply  # noqa: E402

NUMERIC = {"money", "quantity"}
RULES = Rules(Decimal("1.00"), Decimal("1"))
KIND_NAME = {"invoice": "", "purchase_order": " orders, receipts", "goods_receipt": " orders, receipts", "delivery_note": " deliveries"}


def same(found, answer) -> bool:
    return Decimal(found.value) == Decimal(answer["value"]) if found.kind in NUMERIC else found.value == answer["value"]


def points_at(found, answer) -> bool:
    if found.box is None or found.page != answer["page"]:
        return False
    x = (answer["box"][0] + answer["box"][2]) / 2
    y = (answer["box"][1] + answer["box"][3]) / 2
    pad = 0.004
    return found.box[0] - pad <= x <= found.box[2] + pad and found.box[1] - pad <= y <= found.box[3] + pad


def score(truth: dict) -> dict:
    path = ROOT / "fixtures" / "documents" / truth["file"]
    mime = "application/pdf" if path.suffix == ".pdf" else "image/jpeg"
    started = time.perf_counter()
    _, kind, fields = understand(path, mime, 20, 40_000_000, "DMY")
    seconds = time.perf_counter() - started

    result = defaultdict(int)
    mistakes = []
    index = {(f.row, f.key): f for f in fields}
    answers = [((None, k), v) for k, v in truth["fields"].items()]
    answers += [((i, k), v) for i, row in enumerate(truth["lines"]) for k, v in row.items()]
    for slot, answer in answers:
        group = "header" if slot[0] is None else "line"
        found = index.get(slot)
        result[f"{group}_total"] += 1
        if found is None or found.value is None:
            result[f"{group}_empty"] += 1
            mistakes.append(f"empty {slot[1]}" + (f" line {slot[0] + 1}" if slot[0] is not None else ""))
        elif same(found, answer):
            result[f"{group}_correct"] += 1
            result["evidence_total"] += 1
            result["evidence_correct"] += points_at(found, answer)
        else:
            result[f"{group}_wrong"] += 1
            mistakes.append(f"wrong {slot[1]}: read {found.value!r}, answer {answer['value']!r}")
    for f in fields:
        if f.value is not None and f.row is None and f.key not in truth["fields"]:
            result["header_wrong"] += 1
            mistakes.append(f"invented {f.key}: {f.value!r}")

    values = [Value(f.key, f.value, f.row, f.score) for f in fields]
    schema = all_schemas().get(kind) if kind else None
    if schema is None:
        issues = ["UNKNOWN_DOCUMENT_TYPE"]
    else:
        found_issues = check(schema, values, tolerance=Decimal("1.00"), line_tolerance=Decimal("0.05"))
        issues = sorted({i.code for i in found_issues if i.severity == "blocking"})
    review = bool(issues)
    if not review:
        result["silent_wrong"] += result["header_wrong"] + result["line_wrong"]
    decision_ok = review if truth.get("expected_unreadable") else issues == sorted(truth["expected_issues"])
    return {"file": truth["file"], "cohort": truth["cohort"], "source": truth["source"], "seconds": round(seconds, 2),
            "unreadable": bool(truth.get("expected_unreadable")),
            "layout": truth.get("layout"), "review": review, "type_correct": kind == truth["document_type"], "type_found": kind, "type_expected": truth["document_type"], "blocking_issues": issues,
            "decision_correct": decision_ok, "lines_found": len({f.row for f in fields if f.row is not None}),
            "lines_expected": len(truth["lines"]), "mistakes": mistakes,
            "expected": ["UNREADABLE"] if truth.get("expected_unreadable") else sorted(truth["expected_issues"]), **result}, values


def score_simple(truth: dict) -> dict:
    """The same answers, read by the simple method."""
    kind, values = read_simply(ROOT / "fixtures" / "documents" / truth["file"])
    answers = {(None, k): v for k, v in truth["fields"].items()} | {(i, k): v for i, row in enumerate(truth["lines"]) for k, v in row.items()}
    right = {slot for slot, v in values.items() if slot in answers and equal(v, answers[slot]["value"])}
    return {"cohort": truth["cohort"], "source": truth["source"], "type_correct": kind == truth["document_type"], "total": len(answers),
            "correct": len(right), "wrong": len(values) - len(right)}


def equal(a: str, b: str) -> bool:
    try:
        return Decimal(a) == Decimal(b)
    except InvalidOperation:
        return a == b


def share(rs: list[dict]) -> dict:
    """One line for a whole cohort."""
    def total(*keys):
        return sum(r.get(k, 0) for r in rs for k in keys)
    seconds = sorted(r["seconds"] for r in rs)
    return {"documents": len(rs), "values": total("header_total", "line_total"), "correct": total("header_correct", "line_correct"),
            "empty": total("header_empty", "line_empty"), "wrong": total("header_wrong", "line_wrong"), "silent_wrong": total("silent_wrong"),
            "all_correct_documents": sum(not r["mistakes"] for r in rs), "to_a_person": sum(r["review"] for r in rs),
            "should_go_to_a_person": sum(bool(r["expected"]) for r in rs), "type_correct": sum(r["type_correct"] for r in rs),
            "seconds_p50": round(statistics.median(seconds), 2), "seconds_p95": seconds[max(0, math.ceil(0.95 * len(seconds)) - 1)]}


def score_matching(truths: list[dict], values: dict[str, list[Value]], results: list[dict]) -> list[dict]:
    """Uses only what PRISM read. A document with an open problem does not count, as in the application."""
    clean = {r["file"] for r in results if not r["blocking_issues"]}
    kinds = {r["file"]: r["type_found"] for r in results}
    lists = [read_csv((ROOT / "fixtures" / "procurement" / name).read_bytes(), "DMY").records for name in ("orders.csv", "receipts.csv")]
    orders = lists[0] + [order_from(values[f]) for f in clean if kinds[f] == "purchase_order"]
    receipts = lists[1] + [receipt_from(values[f]) for f in clean if kinds[f] == "goods_receipt"]
    decisions = []
    for truth in truths:
        if truth.get("expected_match") is None:
            continue
        invoice = invoice_from(values[truth["file"]])
        found = match(invoice, [o for o in orders if o.reference == invoice.order_reference],
                      [r for r in receipts if r.order_reference == invoice.order_reference], RULES)
        codes = sorted({i.code for i in found.issues})
        decisions.append({"file": truth["file"], "expected": sorted(truth["expected_match"]), "found": codes,
                          "correct": codes == sorted(truth["expected_match"])})
    return decisions


def main() -> None:
    truths = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "fixtures" / "truth").glob("*.json"))]
    scored = [score(t) for t in truths]
    results, values = [r for r, _ in scored], {r["file"]: v for r, v in scored}
    matching = score_matching(truths, values, results)

    groups = defaultdict(list)
    for r in results:
        groups["unreadable" if r["unreadable"] else f"{r['cohort']} / {r['source']}{KIND_NAME[r['type_expected']]}"].append(r)
    summary = {}
    print(f"{'group':36}{'docs':>5}{'header fields':>16}{'line cells':>14}{'evidence':>12}{'wrong':>7}{'silent':>8}{'median s':>10}")
    for name, rs in groups.items():
        def total(key):
            return sum(r.get(key, 0) for r in rs)
        summary[name] = {k: total(k) for k in ("header_total", "header_correct", "header_empty", "header_wrong", "line_total",
                                               "line_correct", "line_empty", "line_wrong", "evidence_total", "evidence_correct",
                                               "silent_wrong")}
        summary[name] |= {"documents": len(rs), "median_seconds": round(statistics.median(r["seconds"] for r in rs), 2)}
        s = summary[name]
        print(f"{name:36}{len(rs):>5}{s['header_correct']:>9} / {s['header_total']:<4}{s['line_correct']:>7} / {s['line_total']:<4}"
              f"{s['evidence_correct']:>6} / {s['evidence_total']:<4}{s['header_wrong'] + s['line_wrong']:>5}{s['silent_wrong']:>8}{s['median_seconds']:>10}")
    simple = [score_simple(t) for t in truths]
    cohorts = {}
    print()
    for name, chosen in {"known layouts": lambda r: r["cohort"] == "dev", "unseen layouts": lambda r: r["cohort"] == "held_out",
                         "unseen, digital": lambda r: r["cohort"] == "held_out" and r["source"] == "native",
                         "unseen, scan or photo": lambda r: r["cohort"] == "held_out" and r["source"] == "scan"}.items():
        mine, theirs = [r for r in results if chosen(r)], [r for r in simple if chosen(r)]
        if not mine:
            continue
        plain_way = {k: sum(r[k] for r in theirs) for k in ("total", "correct", "wrong", "type_correct")}
        cohorts[name] = share(mine) | {"simple_method": plain_way}
        c = cohorts[name]
        print(f"{name:22} {c['documents']:>3} documents: {c['correct']} of {c['values']} correct, {c['empty']} empty, {c['wrong']} wrong ({c['silent_wrong']} silent), "
              f"{c['to_a_person']} to a person ({c['should_go_to_a_person']} should), type {c['type_correct']}, p50 {c['seconds_p50']} s, p95 {c['seconds_p95']} s; "
              f"simple method: {plain_way['correct']} correct, {plain_way['wrong']} wrong, type {plain_way['type_correct']}")
    types = defaultdict(lambda: defaultdict(int))
    for r in results:
        types[r["type_expected"]][r["type_found"] or "not recognised"] += 1
    for expected, found in types.items():
        print(f"  {expected}: {dict(found)}")
    print(f"\ndocument type correct: {sum(r['type_correct'] for r in results)} / {len(results)}")
    print(f"review decision correct: {sum(r['decision_correct'] for r in results)} / {len(results)}")
    print(f"matching decision correct: {sum(m['correct'] for m in matching)} / {len(matching)}")
    for m in matching:
        if not m["correct"]:
            print(f"  {m['file']}: expected {m['expected']}, found {m['found']}")
    for r in results:
        notes = r["mistakes"][:5] + ([f"... and {len(r['mistakes']) - 5} more"] if len(r["mistakes"]) > 5 else [])
        if notes or not r["decision_correct"]:
            print(f"  {r['file']}: {'; '.join(notes)} | issues {r['blocking_issues']}")

    if "--write" in sys.argv:
        out = {"hardware": f"{platform.processor()}, {platform.system()} {platform.release()}", "python": platform.python_version(),
               "note": "Synthetic documents only. Small sample. Not a claim about real customer documents.",
               "cohorts": cohorts, "types": types, "summary": summary, "matching": matching, "documents": results}
        (ROOT / "docs" / "evaluation-results.json").write_text(json.dumps(out, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
