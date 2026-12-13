"""Sprint 5: Master analiz ölçüm betiği (Ollama gerekmez)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("master_plan_eval", ROOT / "model_eval" / "master_plan_eval.py")
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)

GOOD = {
    "not": {"entities": [{"name": "notes", "source": "not", "fields": [{"name": "title", "type": "TEXT"}]},
                         # gereksinimde olmayan tablo (ölçümde qwen3.5 kopyaladı): sistem atar
                         {"name": "books", "source": "kitap", "fields": [{"name": "title", "type": "TEXT"}]}],
            "operations": [{"entity": "notes", "action": a} for a in ("list", "create", "delete")]
            + [{"entity": "books", "action": "create"}]},
    "randevu": {"entities": [{"name": "appointments", "fields": [{"name": "time", "type": "DATETIME"}]}],
                "operations": [{"entity": "appointments", "action": a} for a in ("list", "create", "delete")],
                "rules": [{"entity": "appointments", "action": "create", "rule": "No two at the same time", "source": "aynı saate iki randevu verilmesin",
                           "error": "Time is taken"}]},
}


class Fake:
    def generate(self, prompt, json_mode=True):
        for case in ev.CASES:
            if case["requirement"] in prompt:
                return json.dumps(GOOD.get(case["name"], {"entities": []}))
        raise AssertionError


def test_dogru_cevap_tam_puan_eksik_ve_uydurma_dusurur():
    rows = {r["case"]: r for r in ev.run_model("sahte", None, "", client=Fake())}
    assert rows["not"]["total"] == 100 and rows["randevu"]["total"] == 100
    assert rows["not"]["extra"] == 1 and "books" not in rows["not"]["found"]   # ham cevapta var, sistemde yok
    assert rows["kütüphane"]["valid"] is False and rows["kütüphane"]["total"] == 0
    # randevu kuralı yazılmazsa ve fazladan güncelleme uydurulursa puan düşer
    worse = dict(GOOD["randevu"], rules=[],
                 operations=GOOD["randevu"]["operations"] + [{"entity": "appointments", "action": "update"}])
    s = ev.score(ev.CASES[3], ev.build_plan.parse_analysis(json.dumps(worse)))
    assert s["extra"] == 1 and s["rule"] == 0 and s["total"] == 70
    text = ev.report(list(rows.values()))
    assert "| sahte | 50 |" in text


# --- 13 Ara 2026 SLMS: belgedeki REST ayrıntıları koddan okunur (requirement_facts) ---
SLMS_API = '''
FR-7 An empty book name shall not be saved. The message "Book name cannot be empty." shall be shown.
FR-9 If a book with the same name already exists (case-insensitive comparison), it shall not be saved.
### 5.1 Add a book
`POST /api/books`
| Case | Status | Response body |
| :---- | :---- | :---- |
| Empty title | `400 Bad Request` | `{ "error": "Book name cannot be empty." }` |
| Title too long | `400 Bad Request` | `{ "error": "Book name must be 200 characters or fewer." }` |
| Duplicate title | `409 Conflict` | `{ "error": "This book already exists." }` |
### 5.2 Search books
`GET /api/books?search=<text>`
Response sorted alphabetically by title: { "count": 2, "books": [ ] }
### 5.3 Recent books
`GET /api/books/recent`
- Response `200 OK`: the 3 most recently added books, newest first.
Out of scope: members, loans.
'''


def _slms_raw(entity="books"):
    import json
    return json.dumps({"app_name": "SLMS", "entities": [
        {"name": entity, "singular": "book", "source": "book", "fields": [
            {"name": "title", "type": "TEXT", "required": True, "max_length": 200,
             "messages": {"required": "Book name cannot be"}}]},
        {"name": "members", "singular": "member", "source": "members", "fields": [{"name": "name", "type": "TEXT"}]}],
        "operations": [{"entity": entity, "action": "create", "title": "Add", "source": "Add a book"}],
        "rules": []})


def test_requirement_facts_fills_what_the_model_missed():
    import build_plan as bp
    a = bp.parse_analysis(_slms_raw("books_searched"), SLMS_API)
    assert list(a["entities"]) == ["books"]                       # uydurma ad ve members atıldı
    assert a["entities"]["books"][0]["messages"]["required"] == "Book name cannot be empty."
    assert a["entities"]["books"][0]["messages"]["too_long"] == "Book name must be 200 characters or fewer."
    assert a["rules"][0]["error"] == "This book already exists."   # 409 kuralı
    assert "case-insensitive" in a["rules"][0]["rule"]
    opts = a["list_options"]["books"]
    assert opts["param"] == "search" and opts["order"] == ["title", "asc"]
    assert opts["wrap"] == ["count", "books"]
    assert opts["extra"] == [{"path": "recent", "limit": 3}]


def test_truncated_message_becomes_whole_sentence():
    import build_plan as bp
    req = 'The message "Book name cannot be empty." shall be shown.'
    assert bp.exact_message("Book name cannot be", req) == "Book name cannot be empty."
    assert bp.exact_message("Book name cannot be empty.", req) == "Book name cannot be empty."


def test_requirement_without_rest_section_is_untouched():
    import build_plan as bp
    assert bp.requirement_facts({"entities": {}, "operations": []}, "Users can add notes.") == \
        {"entities": {}, "operations": []}
