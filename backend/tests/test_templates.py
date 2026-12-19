from app.config import BACKEND_DIR
from app.core.templates import TemplateService


def render(**variables):
    return TemplateService(BACKEND_DIR / "templates").render("followup_nudge", variables)


def test_subject_is_plain_text_not_html_escaped():
    r = render(student_name="Sam", topic="vLLM's <API> & tools")
    assert r.subject == "Checking in on vLLM's <API> & tools"


def test_body_escapes_variables():
    r = render(student_name="<script>alert(1)</script>", topic="vLLM's")
    assert "<script>" not in r.html
    assert "&lt;script&gt;" in r.html


def test_subject_line_breaks_are_collapsed():
    r = render(student_name="Sam", topic="RAG\r\nBcc: someone@example.com")
    assert "\r" not in r.subject and "\n" not in r.subject
    assert r.subject == "Checking in on RAG Bcc: someone@example.com"
