"""ResearchService: web search for docs, keeping only links that pass the link check.

Links come from the search grounding metadata, never from model text, and each one is
checked in code (CLAUDE.md rule 12). The summary is untrusted data for the coordinator.
"""

from __future__ import annotations

from pydantic import BaseModel

from app.core.models import Resource
from app.core.ports import LinkChecker, WebSearcher


class ResearchResult(BaseModel):
    summary: str
    resources: list[Resource]
    dropped: int  # sources that failed the link check


class ResearchService:
    def __init__(self, searcher: WebSearcher, links: LinkChecker):
        self._searcher = searcher
        self._links = links

    def research(self, question: str, max_resources: int = 5) -> ResearchResult:
        question = " ".join(question.split())
        if not question:
            raise ValueError("question is required")
        result = self._searcher.search(question)
        resources: list[Resource] = []
        seen: set[str] = set()
        dropped = 0
        for source in result.sources:
            if len(resources) >= max_resources:
                break
            checked = self._links.check(source.url)
            if checked is None:
                dropped += 1
                continue
            if checked.url in seen:
                continue
            seen.add(checked.url)
            title = checked.title or source.title or checked.url
            resources.append(Resource(title=title[:200], url=checked.url))
        return ResearchResult(summary=result.summary.strip()[:4000], resources=resources,
                              dropped=dropped)
