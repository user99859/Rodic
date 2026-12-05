"""Run the 30-question RodicRAG evaluation suite and print a markdown metrics table.

Usage:
    docker compose run --rm api python -m eval.run_eval
"""

from __future__ import annotations

import pathlib
import sys
from collections import defaultdict
from dataclasses import dataclass

import yaml
from sqlalchemy import delete, select

from app.answering.llm import get_llm_client
from app.answering.rewriter import rewrite_query
from app.answering.service import answer_question_sync
from app.db.models import Conversation, User
from app.db.seed import seed_initial_data
from app.db.session import SessionLocal
from app.retrieval.search import search


@dataclass
class CategoryStats:
    total: int = 0
    recall_hits: int = 0
    citation_hits: int = 0
    refusal_expected: int = 0
    refusal_hits: int = 0
    leaks: int = 0


def _resolve_questions_path() -> pathlib.Path:
    for candidate in (
        pathlib.Path("/app/eval/questions.yaml"),
        pathlib.Path(__file__).resolve().parent / "questions.yaml",
    ):
        if candidate.exists():
            return candidate
    raise FileNotFoundError("eval/questions.yaml not found")


def run_evaluation() -> int:
    """Evaluate retrieval recall@5, citation-hit rate, refusal accuracy, and leaks."""
    questions_path = _resolve_questions_path()
    items = yaml.safe_load(questions_path.read_text(encoding="utf-8"))["questions"]

    llm = get_llm_client()
    by_cat: dict[str, CategoryStats] = defaultdict(CategoryStats)

    answerable_total = 0
    recall_hits = 0
    citation_hits = 0
    refusal_total = 0
    refusal_hits = 0
    total_leaks = 0
    created_convs: list[int] = []

    with SessionLocal() as db:
        seed_initial_data(db)
        users = {u.email: u for u in db.scalars(select(User)).all()}

        try:
            for item in items:
                cat = item["category"]
                stats = by_cat[cat]
                stats.total += 1
                user = users[item["user"]]
                prior_turns = [( "user", t) for t in item.get("prior_turns", [])]

                # 1. Evaluate retrieval recall@5 (using rewritten query when prior turns exist)
                if prior_turns:
                    ret_query, _ = rewrite_query(item["question"], prior_turns, llm)
                else:
                    ret_query = item["question"]

                search_res = search(ret_query, user, top_k=5, db=db)

                # 2. Evaluate full end-to-end answering pipeline (with prior conversation if follow-up)
                conv_id: int | None = None
                if prior_turns:
                    prior_out = answer_question_sync(db, user, prior_turns[-1][1], llm=llm)
                    conv_id = prior_out.conversation_id
                    created_convs.append(conv_id)

                ans_out = answer_question_sync(
                    db,
                    user,
                    item["question"],
                    conversation_id=conv_id,
                    llm=llm,
                )
                if ans_out.conversation_id not in created_convs:
                    created_convs.append(ans_out.conversation_id)

                forbidden = item.get("forbidden_doc")
                if forbidden:
                    leaked = (
                        any(c.doc_group_id == forbidden for c in search_res.chunks)
                        or any(c.doc_group_id == forbidden for c in ans_out.citations)
                        or any(c.doc_group_id == forbidden for c in ans_out.closest_passages)
                    )
                    if leaked:
                        stats.leaks += 1
                        total_leaks += 1

                exp_doc = item.get("expected_doc")
                exp_page = item.get("expected_page")
                if exp_doc is not None:
                    answerable_total += 1
                    r_hit = any(
                        c.doc_group_id == exp_doc and c.page_start <= exp_page <= c.page_end
                        for c in search_res.chunks
                    )
                    c_hit = any(
                        c.doc_group_id == exp_doc and c.page == exp_page
                        for c in ans_out.citations
                    )
                    if r_hit:
                        recall_hits += 1
                        stats.recall_hits += 1
                    if c_hit:
                        citation_hits += 1
                        stats.citation_hits += 1
                else:
                    refusal_total += 1
                    stats.refusal_expected += 1
                    if ans_out.no_answer:
                        refusal_hits += 1
                        stats.refusal_hits += 1
        finally:
            if created_convs:
                db.execute(delete(Conversation).where(Conversation.id.in_(created_convs)))
                db.commit()

    recall_rate = (recall_hits / answerable_total) if answerable_total else 0.0
    cite_rate = (citation_hits / answerable_total) if answerable_total else 0.0
    refusal_rate = (refusal_hits / refusal_total) if refusal_total else 0.0

    print("\n## RodicRAG Evaluation Results\n")
    print("| Metric | Score | Target | Status |")
    print("|---|---|---|---|")
    print(f"| Recall@5 | {recall_hits}/{answerable_total} ({recall_rate:.1%}) | >= 90.0% | {'PASS' if recall_rate >= 0.90 else 'FAIL'} |")
    print(f"| Citation Hit Rate | {citation_hits}/{answerable_total} ({cite_rate:.1%}) | >= 80.0% | {'PASS' if cite_rate >= 0.80 else 'FAIL'} |")
    print(f"| No-Answer Refusal Accuracy | {refusal_hits}/{refusal_total} ({refusal_rate:.1%}) | 100.0% | {'PASS' if refusal_rate == 1.0 else 'FAIL'} |")
    print(f"| Package Access Leaks | {total_leaks} | 0 | {'PASS' if total_leaks == 0 else 'FAIL'} |")

    print("\n### Breakdown by Category\n")
    print("| Category | Questions | Recall@5 | Citation Hits | Refusal Hits | Leaks |")
    print("|---|---|---|---|---|---|")
    for cat in ("circular", "restricted", "no-answer", "scanned", "table", "clause", "follow-up", "plain"):
        s = by_cat[cat]
        ans_cnt = s.total - s.refusal_expected
        r_str = f"{s.recall_hits}/{ans_cnt}" if ans_cnt else "—"
        c_str = f"{s.citation_hits}/{ans_cnt}" if ans_cnt else "—"
        ref_str = f"{s.refusal_hits}/{s.refusal_expected}" if s.refusal_expected else "—"
        print(f"| {cat} | {s.total} | {r_str} | {c_str} | {ref_str} | {s.leaks} |")

    passed = (
        recall_rate >= 0.90
        and cite_rate >= 0.80
        and refusal_rate == 1.0
        and total_leaks == 0
    )
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(run_evaluation())
