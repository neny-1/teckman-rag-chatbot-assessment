"""Run the 50-case Teckman assistant benchmark against a local or configured API."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ROOT / "frontend" / "src" / "data" / "benchmarkCases.json"
DEFAULT_OUTPUT = ROOT / "tmp" / "teckman-benchmark-latest.json"


def post_json(url: str, payload: dict, timeout: int = 120) -> dict:
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def diagnose(case: dict, response: dict) -> str:
    expected = case.get("expectedRoute", "company")
    classifier_route = response.get("router_route")
    final_route = response.get("route")
    if not classifier_route or not final_route:
        return "الخادم لم يُرجع مسارًا؛ تحقق من تحديث FastAPI قبل اعتماد القياس."
    if classifier_route != expected and final_route == expected:
        return "خطأ في تصنيف النية، لكن فحص RAG استعاد سؤالًا عن تيكمان وصحح المسار قبل الإجابة."
    if classifier_route != expected:
        return "خطأ تصنيف لم يصححه فحص RAG؛ افحص السؤال وسجل المرشحين لتحديد هل السبب نية مبهمة أم نقص قاعدة المعرفة."
    if final_route != expected:
        return "المصنّف اختار المسار المتوقع، لكن قرار RAG النهائي اختلف؛ افحص عتبة الصلة والمقاطع المرشحة."
    if expected == "company" and not response.get("retrieval_diagnostics"):
        return "التصنيف صحيح؛ لا توجد مقاطع مرشحة، فافحص الفهرسة أو الاسترجاع."
    if expected == "company":
        return "التصنيف صحيح؛ راجع المقاطع المرشحة والاستشهاد ثم احكم على صياغة الإجابة."
    if expected == "out_of_scope":
        return "التصنيف صحيح؛ راجع أن الرد لم يقدّم حقائق خارج نطاق تيكمان."
    return "التصنيف صحيح؛ راجع طبيعية النبرة وملاءمة الرد للسياق."


def save_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-base", default=os.getenv("BENCHMARK_API_BASE", "http://127.0.0.1:8000/api"))
    parser.add_argument("--project-id", default=os.getenv("BENCHMARK_PROJECT_ID", "teckman-interview-demo"))
    parser.add_argument("--case-file", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--delay", type=float, default=0.35, help="Pause between requests to respect provider rate limits.")
    args = parser.parse_args()

    cases = json.loads(args.case_file.read_text(encoding="utf-8"))
    report = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "api_base": args.api_base,
        "project_id": args.project_id,
        "case_count": len(cases),
        "results": [],
    }
    endpoint = f"{args.api_base.rstrip('/')}/answer/{args.project_id}"
    save_report(args.output, report)

    for index, case in enumerate(cases, start=1):
        payload = {
            "query": case["question"],
            "limit": 3,
            "conversation_history": case.get("conversationHistory", []),
            "usage_type": "evaluation",
        }
        item = {
            "id": case["id"],
            "question": case["question"],
            "expected_route": case.get("expectedRoute", "company"),
            "reference_answer": case.get("referenceAnswer", ""),
            "answerable": case.get("answerable", True),
        }
        try:
            response = post_json(endpoint, payload)
            item.update({
                "answer": response.get("answer"),
                "route": response.get("route"),
                "router_route": response.get("router_route", response.get("route")),
                "classification_correct": response.get("router_route", response.get("route")) == item["expected_route"],
                "effective_route_correct": response.get("route") == item["expected_route"],
                "sources": response.get("sources", []),
                "retrieval_candidates": response.get("retrieval_diagnostics", []),
                "usage": response.get("usage", {}),
                "diagnosis": diagnose(case, response),
                "manual_answer_grade": None,
            })
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as error:
            details = error.read().decode("utf-8", errors="replace") if isinstance(error, HTTPError) else str(error)
            item["error"] = details
            item["classification_correct"] = False
            item["effective_route_correct"] = False
            if isinstance(error, HTTPError) and error.code == 429:
                item["diagnosis"] = "لم تُقيّم: مزود النموذج رفض الطلب بسبب حد الاستخدام أو نفاد الحصة."
            else:
                item["diagnosis"] = "لم تُقيّم: راجع خطأ الاتصال أو مزود النموذج."

        report["results"].append(item)
        done = len(report["results"])
        routed = [row for row in report["results"] if row.get("router_route")]
        correct = sum(row.get("classification_correct", False) for row in routed)
        final_correct = sum(row.get("effective_route_correct", False) for row in routed)
        failed = done - len(routed)
        report["routing_summary"] = {
            "completed": done,
            "total_cases": len(cases),
            "not_evaluated": failed,
            "with_route": len(routed),
            "classifier_correct": correct,
            "classifier_accuracy_percent": round(correct * 100 / len(routed), 1) if routed else None,
            "final_route_correct": final_correct,
            "final_route_accuracy_percent": round(final_correct * 100 / len(routed), 1) if routed else None,
            "recovered_by_retrieval": sum(
                row.get("router_route") != row.get("expected_route")
                and row.get("route") == row.get("expected_route")
                for row in routed
            ),
        }
        save_report(args.output, report)
        actual = item.get("router_route") or "ERROR"
        final_route = item.get("route") or "ERROR"
        status = "OK" if item.get("effective_route_correct") else "CHECK"
        print(f"{index:02d}/{len(cases)} {status} expected={item['expected_route']} classifier={actual} final={final_route} id={case['id']}", flush=True)
        if args.delay and index < len(cases):
            time.sleep(args.delay)

    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    save_report(args.output, report)
    summary = report["routing_summary"]
    print(
        f"\nClassifier: {summary['classifier_correct']}/{summary['with_route']} "
        f"({summary['classifier_accuracy_percent']}%); final route: "
        f"{summary['final_route_correct']}/{summary['with_route']} "
        f"({summary['final_route_accuracy_percent']}%), retrieval recoveries: {summary['recovered_by_retrieval']}; "
        f"not evaluated: {summary['not_evaluated']}/{summary['total_cases']}. "
        "Answers are saved for separate evidence-based review.\n"
        f"Report: {args.output}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
