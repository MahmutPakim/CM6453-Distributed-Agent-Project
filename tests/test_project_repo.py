"""S3-06: Paylaşılan proje deposu testleri. Ollama gerekmez; geçici klasör kullanılır."""
import subprocess
import threading

import pytest

import project_repo
from project_repo import (ProjectRepoError, init_project, project_dir,
                          project_summary, save_task_files)

needs_git = pytest.mark.skipif(not project_repo.git_available(), reason="git kurulu değil")

# Bir çalıştırmada dört ajanın sonucu (bağımlılık sırasıyla)
RESULTS = [
    ("agent_esra", "database", {"database/schema.sql": "CREATE TABLE books (id INTEGER);"}),
    ("agent_merve", "backend", {"backend/app.py": "print('api')\n"}),
    ("agent_melisa", "frontend", {"frontend/index.html": "<html></html>"}),
    ("agent_okan", "testing", {"tests/test_app.py": "def test_ok():\n    assert True\n"}),
]


def _git_log(path):
    out = subprocess.run(["git", "log", "--reverse", "--format=%an|%ae|%cn"], cwd=path,
                         capture_output=True, text=True, check=True).stdout
    return [line.split("|") for line in out.splitlines()]


def test_init_project_klasor_yapisini_kurar(tmp_path):
    info = init_project(1, "Online kütüphane", base_dir=tmp_path)
    path = tmp_path / "1"
    assert info["path"] == str(path)
    for folder in ("database", "backend", "frontend", "tests"):
        assert (path / folder).is_dir()


@needs_git
def test_init_project_git_deposu_acar_ama_commit_atmaz(tmp_path):
    info = init_project(1, "Online kütüphane", base_dir=tmp_path)
    assert info["git"] is True
    assert (tmp_path / "1" / ".git").is_dir()
    assert project_summary(1, base_dir=tmp_path)["commits"] == []


@needs_git
def test_dort_ajan_sonucu_dort_dosya_ve_dort_commit(tmp_path):
    init_project(7, "Online kütüphane", base_dir=tmp_path)
    for agent, category, files in RESULTS:
        res = save_task_files(7, agent, category, files, title=f"{category} görevi",
                              task_id=f"uuid-{category}", base_dir=tmp_path)
        assert res["commit"] and res["warning"] is None
        assert res["paths"] == list(files)

    summary = project_summary(7, base_dir=tmp_path)
    assert summary["files"] == ["backend/app.py", "database/schema.sql",
                                "frontend/index.html", "tests/test_app.py"]
    assert [c["author"] for c in summary["commits"]] == [r[0] for r in RESULTS]
    assert summary["commits"][0]["message"] == "database: database görevi"
    # yazar ajan, commit'i atan Master
    log = _git_log(tmp_path / "7")
    assert log[1] == ["agent_merve", "agent_merve@cm6453.local", "Master Agent"]
    assert (tmp_path / "7" / "backend" / "app.py").read_text(encoding="utf-8") == "print('api')\n"


@needs_git
def test_init_yapilmadan_gelen_sonuc_da_kaydedilir(tmp_path):
    res = save_task_files(3, "agent_esra", "database", {"database/schema.sql": "x"},
                          base_dir=tmp_path)
    assert res["commit"]
    assert len(project_summary(3, base_dir=tmp_path)["commits"]) == 1


@needs_git
def test_ayni_icerik_tekrar_gelirse_yeni_commit_atilmaz(tmp_path):
    files = {"database/schema.sql": "CREATE TABLE t (id INTEGER);"}
    save_task_files(1, "agent_esra", "database", files, base_dir=tmp_path)
    res = save_task_files(1, "agent_esra", "database", files, base_dir=tmp_path)
    assert res["commit"] is None
    assert "değişmedi" in res["warning"]
    assert len(project_summary(1, base_dir=tmp_path)["commits"]) == 1


@pytest.mark.parametrize("bad_path", [
    "../evil.py",
    "backend/../../evil.py",
    "/etc/passwd",
    "C:/Windows/evil.py",
    "backend/.git/config",
    "database/schema.sql",   # backend ajanı database/ altına yazamaz
    "app.py",                # klasörsüz
    "backend",               # yalnızca klasör adı
    "",
])
def test_guvensiz_ya_da_yabanci_yol_reddedilir(tmp_path, bad_path):
    with pytest.raises(ProjectRepoError):
        save_task_files(1, "agent_merve", "backend", {bad_path: "x"}, base_dir=tmp_path)
    assert not (tmp_path.parent / "evil.py").exists()


def test_bir_yol_hataliysa_hicbir_dosya_yazilmaz(tmp_path):
    files = {"backend/app.py": "ok", "../evil.py": "x"}
    with pytest.raises(ProjectRepoError):
        save_task_files(1, "agent_merve", "backend", files, base_dir=tmp_path)
    assert not (tmp_path / "1" / "backend" / "app.py").exists()


def test_windows_yolu_kabul_edilir(tmp_path):
    res = save_task_files(1, "agent_merve", "backend", {"backend\\app.py": "x"},
                          base_dir=tmp_path)
    assert res["paths"] == ["backend/app.py"]
    assert (tmp_path / "1" / "backend" / "app.py").exists()


@pytest.mark.parametrize("kwargs", [
    {"category": "master"},
    {"agent_name": ""},
    {"files": {}},
    {"files": {"backend/app.py": 123}},
])
def test_gecersiz_girdi_reddedilir(tmp_path, kwargs):
    args = {"agent_name": "agent_merve", "category": "backend",
            "files": {"backend/app.py": "x"}, **kwargs}
    with pytest.raises(ProjectRepoError):
        save_task_files(1, base_dir=tmp_path, **args)


@pytest.mark.parametrize("bad_id", ["../1", "a/b", "", "1 2"])
def test_gecersiz_requirement_id_reddedilir(tmp_path, bad_id):
    with pytest.raises(ProjectRepoError):
        project_dir(bad_id, base_dir=tmp_path)


@needs_git
def test_ayni_anda_gelen_sonuclar_sirayla_commitlenir(tmp_path):
    init_project(5, "eşzamanlı", base_dir=tmp_path)
    errors = []

    def worker(agent, category, files):
        try:
            res = save_task_files(5, agent, category, files, base_dir=tmp_path)
            assert res["commit"], res["warning"]
        except Exception as exc:  # thread içindeki hata testi düşürsün
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=r) for r in RESULTS]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(project_summary(5, base_dir=tmp_path)["commits"]) == 4


@needs_git
def test_ayni_numarali_eski_proje_kenara_tasinir(tmp_path):
    init_project(1, "Eski gereksinim", base_dir=tmp_path)
    save_task_files(1, "agent_esra", "database", {"database/schema.sql": "eski"},
                    base_dir=tmp_path)

    info = init_project(1, "Yeni gereksinim", base_dir=tmp_path)
    assert info["archived"] and "1-eski-" in info["archived"]
    assert project_summary(1, base_dir=tmp_path)["files"] == []
    old = project_summary(info["archived"].rsplit("/", 1)[-1], base_dir=tmp_path)
    assert old["files"] == ["database/schema.sql"]


@needs_git
def test_ayni_gereksinim_icin_tekrar_init_klasore_dokunmaz(tmp_path):
    init_project(1, "Aynı  gereksinim", base_dir=tmp_path)
    save_task_files(1, "agent_esra", "database", {"database/schema.sql": "x"},
                    base_dir=tmp_path)
    info = init_project(1, "Aynı gereksinim", base_dir=tmp_path)
    assert info["archived"] is None
    assert len(project_summary(1, base_dir=tmp_path)["commits"]) == 1


def test_git_yoksa_dosyalar_yine_yazilir(tmp_path, monkeypatch):
    monkeypatch.setattr(project_repo.shutil, "which", lambda name: None)
    init_project(1, "gitsiz", base_dir=tmp_path)
    res = save_task_files(1, "agent_esra", "database", {"database/schema.sql": "x"},
                          base_dir=tmp_path)
    assert res["commit"] is None
    assert "git bulunamadı" in res["warning"]
    assert (tmp_path / "1" / "database" / "schema.sql").read_text(encoding="utf-8") == "x"
    assert project_summary(1, base_dir=tmp_path)["commits"] == []


def test_olmayan_proje_ozeti(tmp_path):
    assert project_summary(42, base_dir=tmp_path) == {
        "path": str(tmp_path / "42"), "exists": False, "files": [], "commits": []}


def test_varsayilan_klasor_configten_gelir():
    from shared import config
    assert project_dir(1) == config.PROJECTS_DIR / "1"
