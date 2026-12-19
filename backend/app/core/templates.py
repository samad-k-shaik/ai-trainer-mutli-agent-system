"""Email templates: `templates/{id}.md.j2` with a simple front matter block.

---
subject: Session {{ session_no }} recap
kind: recap
required: student_name, session_no, topics
lists: topics
---
<p>Hi {{ student_name }}, ...</p>
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, StrictUndefined, TemplateError, select_autoescape
from pydantic import BaseModel


class TemplateValidationError(ValueError):
    pass


class EmailTemplate(BaseModel):
    id: str
    kind: str
    subject: str
    body: str
    required: list[str]
    lists: list[str] = []  # variables that must be lists (the body loops over them)
    links: list[str] = []  # lists of {title, url}; every url is checked before a draft exists


class Rendered(BaseModel):
    subject: str
    html: str


def _parse(template_id: str, text: str) -> EmailTemplate:
    if not text.startswith("---"):
        raise TemplateValidationError(f"{template_id}: missing front matter")
    _, header, body = text.split("---", 2)
    meta: dict[str, str] = {}
    for line in header.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    required = _names(meta.get("required", ""))
    return EmailTemplate(
        id=template_id,
        kind=meta.get("kind", "general"),
        subject=meta["subject"],
        body=body.strip(),
        required=required,
        lists=_names(meta.get("lists", "")),
        links=_names(meta.get("links", "")),
    )


def _check_link_items(template_id: str, key: str, items: Any) -> None:
    if not isinstance(items, list):
        raise TemplateValidationError(f"{template_id}: {key} must be a list")
    for i, item in enumerate(items):
        ok = (isinstance(item, dict) and isinstance(item.get("title"), str) and item["title"].strip()
              and isinstance(item.get("url"), str) and item["url"].startswith("https://"))
        if not ok:
            raise TemplateValidationError(
                f"{template_id}: {key}[{i}] needs a title and an https url")


def _names(csv: str) -> list[str]:
    return [v.strip() for v in csv.split(",") if v.strip()]


def _one_line(text: str) -> str:
    """A subject is a single header line: collapse CR/LF and runs of whitespace."""
    return " ".join(text.split())


class TemplateService:
    def __init__(self, directory: Path):
        # The body is HTML, so variables are escaped. The subject is a plain-text header,
        # so escaping would show entities like &#39; in the inbox.
        self._html_env = Environment(
            undefined=StrictUndefined, autoescape=select_autoescape(default=True)
        )
        self._text_env = Environment(undefined=StrictUndefined, autoescape=False)
        self._templates: dict[str, EmailTemplate] = {}
        for path in sorted(directory.glob("*.md.j2")):
            tid = path.name.removesuffix(".md.j2")
            self._templates[tid] = _parse(tid, path.read_text())

    def list(self, kind: str | None = None) -> list[EmailTemplate]:
        return [t for t in self._templates.values() if kind is None or t.kind == kind]

    def get(self, template_id: str) -> EmailTemplate:
        try:
            return self._templates[template_id]
        except KeyError as exc:
            raise TemplateValidationError(f"unknown template: {template_id}") from exc

    def render(self, template_id: str, variables: dict[str, Any]) -> Rendered:
        tpl = self.get(template_id)
        missing = [k for k in tpl.required if k not in variables]
        if missing:
            raise TemplateValidationError(f"{template_id}: missing variables {missing}")
        not_lists = [k for k in tpl.lists if k in variables and not isinstance(variables[k], list)]
        if not_lists:
            raise TemplateValidationError(f"{template_id}: must be lists {not_lists}")
        for key in tpl.links:
            _check_link_items(template_id, key, variables.get(key, []))
        try:
            subject = self._text_env.from_string(tpl.subject).render(**variables)
            html = self._html_env.from_string(tpl.body).render(**variables)
        except TemplateError as exc:
            raise TemplateValidationError(f"{template_id}: {exc}") from exc
        return Rendered(subject=_one_line(subject), html=html)
