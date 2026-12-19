"""Master analizi: belgedeki API ayrıntıları koddan okunur (küçük model kaçırsa da)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "master-agent"), str(ROOT)]

import build_plan as bp  # noqa: E402

REQ = '''### 3.2
The message "Book name cannot be empty." shall be shown.
If a book with the same name already exists (case-insensitive comparison), it shall not be saved.
### 5.1 Add a book
`POST /api/books`
| Case | Status | Response body |
| :---- | :---- | :---- |
| Saved | `201 Created` | `{ "id": 7 }` |
| Empty title | `400 Bad Request` | `{ "error": "Book name cannot be empty." }` |
| Title too long | `400 Bad Request` | `{ "error": "Book name must be 200 characters or fewer." }` |
| Duplicate title | `409 Conflict` | `{ "error": "This book already exists." }` |
### 5.2 Search
`GET /api/books?search=<text>` sorted alphabetically by title:
{ "count": 2, "books": [ { "id": 3 } ] }
### 5.3 Recent
`GET /api/books/recent`
- the 3 most recently added books
'''


def _analysis(entity="books_searched"):
    return {"entities": {entity: [{"name": "title", "type": "TEXT", "required": True, "max_length": 200,
                                   "messages": {"required": "Book name cannot be"}}]},
            "operations": [{"entity": entity, "action": "list", "title": "Search", "ui": ""},
                           {"entity": entity, "action": "create", "title": "Add", "ui": ""}],
            "rules": [], "app_name": "", "singulars": {}, "sources": {entity: ""}, "list_options": {}}


def test_exact_message_completes_truncated_sentence():
    assert bp.exact_message("Book name cannot be", REQ) == "Book name cannot be empty."


def test_exact_message_leaves_complete_and_unquoted_text():
    assert bp.exact_message("Book name cannot be empty.", REQ) == "Book name cannot be empty."
    assert bp.exact_message("cannot be empty.", REQ) == "cannot be empty."


def test_facts_fill_messages_rule_and_list_options():
    r = bp.requirement_facts(_analysis(), REQ)
    assert list(r["entities"]) == ["books"]            # model adı API adresindeki adla değişir
    f = r["entities"]["books"][0]
    assert f["messages"]["required"] == "Book name cannot be empty."
    assert f["messages"]["too_long"] == "Book name must be 200 characters or fewer."
    assert r["rules"][0]["error"] == "This book already exists."
    assert "case-insensitive" in r["rules"][0]["rule"]
    assert r["list_options"]["books"] == {"param": "search", "order": ["title", "asc"],
                                          "wrap": ["count", "books"],
                                          "extra": [{"path": "recent", "limit": 3}]}


def test_facts_do_nothing_without_api_details():
    r = bp.requirement_facts(_analysis("notes"), "Users keep notes. They can add and list notes.")
    assert r["rules"] == [] and r["list_options"] == {}
