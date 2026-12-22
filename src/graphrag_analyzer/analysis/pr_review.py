from __future__ import annotations

from pathlib import Path
from typing import Any

from graphrag_analyzer.analysis.auditor import run_static_and_graph_audit
from graphrag_analyzer.analysis.health import analyze_git_diff_impact

PR_COMMENT_MARKER = "<!-- graphrag-pr-review -->"

GITHUB_PR_WORKFLOW_YAML = """name: GraphRAG PR Review & Impact Gate

on:
  pull_request:
    types: [opened, synchronize, reopened]

permissions:
  contents: read
  pull-requests: write

jobs:
  graphrag-review:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Install GraphRAG Analyzer
        run: pip install graphrag-code-analyzer

      - name: Run GraphRAG PR Review ($0 offline)
        id: review
        run: |
          graphrag --offline pr-review . \\
            --base "origin/${{ github.base_ref }}" \\
            --lang en \\
            --markdown-out pr-review.md \\
            --fail-on none

      - name: Post or update PR comment
        uses: actions/github-script@v7
        with:
          script: |
            const fs = require('fs');
            const body = fs.readFileSync('pr-review.md', 'utf8');
            const marker = '<!-- graphrag-pr-review -->';
            const { data: comments } = await github.rest.issues.listComments({
              owner: context.repo.owner,
              repo: context.repo.repo,
              issue_number: context.issue.number,
            });
            const existing = comments.find((c) => c.body && c.body.includes(marker));
            if (existing) {
              await github.rest.issues.updateComment({
                owner: context.repo.owner,
                repo: context.repo.repo,
                comment_id: existing.id,
                body,
              });
            } else {
              await github.rest.issues.createComment({
                owner: context.repo.owner,
                repo: context.repo.repo,
                issue_number: context.issue.number,
                body,
              });
            }
"""


def _norm_rel(path_str: str) -> str:
    return str(path_str or "").replace("\\", "/").lstrip("./")


def build_pr_review_report(
    *,
    db_path: Path,
    repo_dir: Path,
    base_ref: str = "HEAD~1",
    lang: str = "en",
    depth: int = 3,
) -> dict[str, Any]:
    """Combine Git diff blast-radius impact with static/graph audit for changed files."""
    use_lang = lang if lang in ("ru", "uk", "en") else "en"
    diff_data = analyze_git_diff_impact(
        db_path=db_path,
        repo_dir=repo_dir,
        ref=base_ref,
        depth=depth,
    )
    audit = run_static_and_graph_audit(db_path=db_path, repo_dir=repo_dir, lang=use_lang)

    changed_files = {_norm_rel(f) for f in diff_data.get("changed_files", [])}
    all_findings = audit.get("findings", []) or []
    changed_findings = [
        f for f in all_findings if _norm_rel(f.get("file_path", "")) in changed_files
    ]
    # If diff has no changed files (e.g. initial commit), fall back to top findings summary
    scoped_findings = changed_findings if changed_files else all_findings

    crit_count = sum(
        1 for f in scoped_findings if str(f.get("severity", "")).lower() in ("critical", "high")
    )
    warn_count = sum(
        1 for f in scoped_findings if str(f.get("severity", "")).lower() in ("warning", "medium")
    )
    info_count = max(0, len(scoped_findings) - crit_count - warn_count)

    report = {
        "base_ref": base_ref,
        "lang": use_lang,
        "health_score": int(audit.get("health_score", 100)),
        "cycles_count": int(audit.get("cycles_count", 0)),
        "changed_files": sorted(changed_files),
        "changed_nodes_count": len(diff_data.get("changed_nodes", [])),
        "impacted_callers": diff_data.get("impacted_callers", []),
        "impacted_tests": diff_data.get("impacted_tests", []),
        "risk_level": diff_data.get("risk_level", "low"),
        "findings": scoped_findings,
        "counts": {
            "critical": crit_count,
            "warning": warn_count,
            "info": info_count,
            "total": len(scoped_findings),
        },
        "taint_flows_count": len(audit.get("taint_flows", []) or []),
    }
    report["markdown"] = format_pr_review_markdown(report)
    return report


def format_pr_review_markdown(report: dict[str, Any]) -> str:
    """Render a concise GitHub PR review comment with an idempotent update marker."""
    lang = report.get("lang", "en")
    counts = report.get("counts", {})
    labels = {
        "ru": {
            "title": "GraphRAG PR-ревью и радиус влияния",
            "health": "Здоровье проекта",
            "risk": "Риск изменений",
            "changed": "Изменено файлов",
            "blast": "Затронуто вызывающих узлов",
            "tests": "Затронуто тестов",
            "issues": "Проблемы в изменённых файлах",
            "top_callers": "Основные затронутые узлы",
            "top_findings": "Замечания безопасности и архитектуры",
            "clean": "Новых критических проблем в изменённых файлах не обнаружено.",
        },
        "uk": {
            "title": "GraphRAG PR-рев'ю та радіус впливу",
            "health": "Здоров'я проєкту",
            "risk": "Ризик змін",
            "changed": "Змінено файлів",
            "blast": "Зачеплено вузлів виклику",
            "tests": "Зачеплено тестів",
            "issues": "Проблеми у змінених файлах",
            "top_callers": "Основні зачеплені вузли",
            "top_findings": "Зауваження безпеки та архітектури",
            "clean": "Нових критичних проблем у змінених файлах не виявлено.",
        },
        "en": {
            "title": "GraphRAG PR Review & Blast Radius",
            "health": "Project Health",
            "risk": "Change Risk",
            "changed": "Changed Files",
            "blast": "Impacted Callers",
            "tests": "Affected Tests",
            "issues": "Issues in Changed Files",
            "top_callers": "Top Impacted Callers",
            "top_findings": "Security & Architecture Findings",
            "clean": "No issues detected in changed files.",
        },
    }.get(lang, {})

    risk_upper = str(report.get("risk_level", "low")).upper()
    lines = [
        PR_COMMENT_MARKER,
        f"## {labels['title']}",
        "",
        f"| {labels['health']} | {labels['risk']} | {labels['changed']} | {labels['blast']} | {labels['tests']} |",
        "| :---: | :---: | :---: | :---: | :---: |",
        (
            f"| **{report.get('health_score', 100)}/100** | **{risk_upper}** | "
            f"{len(report.get('changed_files', []))} | {len(report.get('impacted_callers', []))} | "
            f"{len(report.get('impacted_tests', []))} |"
        ),
        "",
        (
            f"**{labels['issues']}:** "
            f"Critical `{counts.get('critical', 0)}` · "
            f"Warning `{counts.get('warning', 0)}` · "
            f"Info `{counts.get('info', 0)}`"
        ),
    ]

    callers = report.get("impacted_callers", []) or []
    if callers:
        lines.extend(["", f"### {labels['top_callers']}"])
        for cid in callers[:8]:
            lines.append(f"- `{cid}`")

    findings = report.get("findings", []) or []
    lines.extend(["", f"### {labels['top_findings']}"])
    if not findings:
        lines.append(f"- {labels['clean']}")
    else:
        for f in findings[:10]:
            sev = str(f.get("severity", "info")).upper()
            lines.append(
                f"- **[{sev}]** `{f.get('rule_id', 'audit')}` — {f.get('title', '')} "
                f"(`{f.get('file_path', '')}:{f.get('lineno', 0)}`)"
            )
            rec = str(f.get("recommendation", "")).strip()
            if rec:
                lines.append(f"  - {rec}")

    lines.extend(["", "_Generated locally at $0 by GraphRAG Code Analyzer (`graphrag pr-review`)._"])
    return "\n".join(lines)
