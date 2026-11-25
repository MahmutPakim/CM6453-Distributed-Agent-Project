"""
Paylaşılan proje deposu (S3-06).

Ajanlar farklı bilgisayarlarda çalıştığı için diski paylaşmaz; ürettikleri kod
TASK_RESULT mesajının `files` alanında ({"backend/app.py": "kod"}) Master'a gelir.
Bu modül o dosyaları her gereksinim için ayrı bir klasöre yazar:

    PROJECTS_DIR/<requirement_id>/
        database/  backend/  frontend/  tests/

Klasör bir git deposudur; her ajanın sonucu, yazarı o ajan olan ayrı bir commit
olur. Sprint 4'teki Integration Agent bu geçmişin üzerine kurulacak.

    init_project(requirement_id, requirement_text)   -> klasörü ve git deposunu hazırlar
    save_task_files(requirement_id, agent_name, category, files, title)
                                                     -> dosyaları yazar, commit atar
    project_summary(requirement_id)                  -> dosya listesi + git log (panel / demo)

Git kurulu değilse dosyalar yine yazılır, yalnızca commit atlanır (uyarı döner).
"""
import logging
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Optional

# shared/ klasörünü import edebilmek için repo kökünü yola ekle
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shared import config  # noqa: E402

logger = logging.getLogger(__name__)

# Görev kategorisi -> proje içindeki klasör (S4-02 integration dahil)
CATEGORY_DIRS = {
    "database": "database",
    "backend": "backend",
    "frontend": "frontend",
    "testing": "testing",
    "integration": "integration",
}

# testing ajanı hem testing/ (güncel standart) hem tests/ (geriye dönük) altına yazabilir
ALLOWED_CATEGORY_DIRS = {
    "database": ("database",),
    "backend": ("backend",),
    "frontend": ("frontend",),
    "testing": ("testing", "tests"),
    "integration": ("integration",),
}

# Commit'i atan (committer) Master; yazar (author) sonucu üreten ajandır.
MASTER_IDENTITY = ("Master Agent", "master@cm6453.local")
EMAIL_DOMAIN = "cm6453.local"
GIT_TIMEOUT = 30  # saniye

_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class ProjectRepoError(ValueError):
    """Dosyalar proje klasörüne yazılamaz (geçersiz yol, kategori ya da id)."""


def _base_dir(base_dir) -> Path:
    return Path(base_dir) if base_dir is not None else Path(config.PROJECTS_DIR)


def project_dir(requirement_id, base_dir=None) -> Path:
    """Gereksinimin proje klasörü: PROJECTS_DIR/<requirement_id>."""
    rid = str(requirement_id).strip()
    if not _SAFE_ID.match(rid):
        raise ProjectRepoError(f"Geçersiz requirement_id: {requirement_id!r}")
    return _base_dir(base_dir) / rid


def _lock_for(path: Path) -> threading.Lock:
    # Aynı projeye aynı anda gelen sonuçların git işlemleri sırayla yapılır.
    key = str(path.resolve())
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def git_available() -> bool:
    return shutil.which("git") is not None


def _git(path: Path, *args: str) -> str:
    name, email = MASTER_IDENTITY
    cmd = ["git", "-c", f"user.name={name}", "-c", f"user.email={email}",
           "-c", "commit.gpgsign=false", *args]
    result = subprocess.run(cmd, cwd=path, capture_output=True, text=True,
                            timeout=GIT_TIMEOUT, check=True)
    return result.stdout


def _read_description(path: Path) -> Optional[str]:
    desc = path / ".git" / "description"
    try:
        return desc.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _archive(path: Path) -> Path:
    """Önceki çalıştırmadan kalan aynı numaralı klasörü kenara taşır
    (ör. --fresh ile DB sıfırlanınca requirement_id yeniden 1'den başlar)."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"{path.name}-eski-{stamp}")
    n = 1
    while target.exists():
        n += 1
        target = path.with_name(f"{path.name}-eski-{stamp}-{n}")
    path.rename(target)
    logger.info("Eski proje klasörü taşındı: %s -> %s", path, target)
    return target


def _prepare(path: Path) -> Optional[str]:
    """Alt klasörleri oluşturur ve gerekiyorsa git deposunu başlatır.
    Döndürür: uyarı metni ya da None."""
    for folder in CATEGORY_DIRS.values():
        (path / folder).mkdir(parents=True, exist_ok=True)
    if (path / ".git").is_dir():
        return None
    if not git_available():
        return "git bulunamadı; dosyalar yazıldı ama commit atılmadı"
    try:
        _git(path, "init", "-q")
    except (subprocess.SubprocessError, OSError) as exc:
        logger.warning("git init başarısız (%s): %s", path, exc)
        return f"git init başarısız: {exc}"
    return None


def init_project(requirement_id, requirement_text: str = "", base_dir=None) -> dict:
    """Gereksinim için proje klasörünü ve git deposunu hazırlar (ilk commit atılmaz;
    böylece git log'da yalnızca ajanların commit'leri görünür).

    Aynı numaralı klasör başka bir gereksinime aitse önce kenara taşınır.
    Aynı gereksinim için tekrar çağrılırsa klasöre dokunmaz.
    Döndürür: {"path", "git", "archived", "warning"}
    """
    path = project_dir(requirement_id, base_dir)
    text = " ".join(str(requirement_text or "").split())
    archived = None
    with _lock_for(path):
        if path.exists() and any(path.iterdir()):
            if _read_description(path) != text:
                archived = str(_archive(path))
        path.mkdir(parents=True, exist_ok=True)
        warning = _prepare(path)
        if (path / ".git").is_dir():
            # git'in kendi açıklama dosyası; gereksinim metnini burada saklarız
            (path / ".git" / "description").write_text(text + "\n", encoding="utf-8")
    return {"path": str(path), "git": (path / ".git").is_dir(),
            "archived": archived, "warning": warning}


def _safe_relpath(raw: str, category: str) -> PurePosixPath:
    """Ajanın gönderdiği yolu doğrular: göreli olmalı, '..' ya da .git içermemeli
    ve ajanın kendi klasöründe olmalı (database ajanı backend/ altına yazamaz)."""
    if not isinstance(raw, str) or not raw.strip():
        raise ProjectRepoError("Dosya yolu boş olamaz.")
    text = raw.strip().replace("\\", "/")  # Windows'tan gelen yollar
    rel = PurePosixPath(text)
    if rel.is_absolute() or re.match(r"^[A-Za-z]:", text):
        raise ProjectRepoError(f"Mutlak yol kabul edilmez: {raw!r}")
    parts = [p for p in rel.parts if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ProjectRepoError(f"Geçersiz dosya yolu: {raw!r}")
    if any(p.lower() == ".git" for p in parts):
        raise ProjectRepoError(f".git içine yazılamaz: {raw!r}")
    allowed = ALLOWED_CATEGORY_DIRS[category]
    if parts[0] not in allowed or len(parts) < 2:
        folder = CATEGORY_DIRS[category]
        raise ProjectRepoError(
            f"{category} ajanı yalnızca {folder}/ altına yazabilir: {raw!r}")
    return PurePosixPath(*parts)


def save_task_files(requirement_id, agent_name: str, category: str, files: dict,
                    title: str = "", task_id=None, base_dir=None) -> dict:
    """Ajanın ürettiği dosyaları proje klasörüne yazar ve ajan adına commit atar.

    files : {"backend/app.py": "kod", ...} (TASK_RESULT.files)
    Geçersiz kategori / yol varsa hiçbir dosya yazılmadan ProjectRepoError fırlatılır.
    Döndürür: {"path", "paths", "commit", "warning"}
              commit: kısa commit kimliği; git yoksa ya da içerik değişmediyse None.
    """
    if category not in CATEGORY_DIRS:
        raise ProjectRepoError(f"Geçersiz görev kategorisi: {category!r}")
    if not agent_name or not str(agent_name).strip():
        raise ProjectRepoError("agent_name boş olamaz.")
    if not isinstance(files, dict) or not files:
        raise ProjectRepoError("Yazılacak dosya yok (files boş).")

    # Önce tüm yolları doğrula; biri bile hatalıysa hiçbir şey yazılmaz.
    entries = []
    for raw, content in files.items():
        if not isinstance(content, str):
            raise ProjectRepoError(f"{raw!r} dosyasının içeriği metin olmalı.")
        entries.append((_safe_relpath(raw, category), content))

    path = project_dir(requirement_id, base_dir)
    agent = str(agent_name).strip()
    with _lock_for(path):
        path.mkdir(parents=True, exist_ok=True)
        warning = _prepare(path)
        for rel, content in entries:
            target = path.joinpath(*rel.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        paths = [str(rel) for rel, _ in entries]
        commit = None
        if warning is None:
            commit, warning = _commit(path, paths, agent, category, title, task_id)

    if warning:
        logger.warning("Proje %s (%s): %s", requirement_id, agent, warning)
    return {"path": str(path), "paths": paths, "commit": commit, "warning": warning}


def _ensure_git_repo(path: Path, requirement_text: str = "") -> Optional[str]:
    """Mevcut proje klasöründe .git deposu yoksa başlatır (dosyalara dokunmaz)."""
    if not (path / ".git").is_dir():
        if not git_available():
            return "git bulunamadı; dosyalar yazıldı ama commit atılmadı"
        try:
            _git(path, "init", "-q")
        except (subprocess.SubprocessError, OSError) as exc:
            logger.warning("git init başarısız (%s): %s", path, exc)
            return f"git init başarısız: {exc}"
    text = " ".join(str(requirement_text or "").split())
    if text and (path / ".git").is_dir():
        try:
            (path / ".git" / "description").write_text(text + "\n", encoding="utf-8")
        except OSError:
            pass
    return None


def commit_project_files(requirement_id, agent_name: str, category: str,
                         paths: list, title: str = "", task_id=None,
                         requirement_text: str = "", base_dir=None) -> dict:
    """project_writer tarafından zaten diske yazılmış dosyaları yerel git deposunda
    ajan adına commit'ler (ControlCenter._write_project entegrasyonu).

    Git yoksa veya içerik değişmediyse hata fırlatmaz; commit=None ve warning döner.
    """
    path = project_dir(requirement_id, base_dir)
    agent = str(agent_name or "").strip() or "master"
    cat = str(category or "").strip() or "project"
    safe_paths = []
    for raw in paths or []:
        if not isinstance(raw, str) or not raw.strip():
            continue
        rel = PurePosixPath(raw.strip().replace("\\", "/"))
        if rel.is_absolute() or any(p in ("..", "", ".") for p in rel.parts):
            continue
        if any(p.lower() == ".git" for p in rel.parts):
            continue
        if path.joinpath(*rel.parts).is_file():
            safe_paths.append(str(rel))
    if not safe_paths:
        return {"path": str(path), "paths": [], "commit": None, "warning": "commitlenecek dosya yok"}

    with _lock_for(path):
        warning = _ensure_git_repo(path, requirement_text)
        commit = None
        if warning is None:
            commit, warning = _commit(path, safe_paths, agent, cat, title, task_id)

    if warning and "değişmedi" not in warning:
        logger.warning("Proje %s (%s): %s", requirement_id, agent, warning)
    return {"path": str(path), "paths": safe_paths, "commit": commit, "warning": warning}


def _commit(path: Path, paths: list, agent: str, category: str, title: str, task_id):
    message = f"{category}: {title.strip() or 'görev çıktısı'}"
    if task_id:
        message += f"\n\nTask: {task_id}"
    author = f"{agent} <{agent}@{EMAIL_DOMAIN}>"
    try:
        _git(path, "add", "--", *paths)
        staged = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=path,
                                timeout=GIT_TIMEOUT)
        if staged.returncode == 0:
            return None, "içerik değişmedi; yeni commit atılmadı"
        _git(path, "commit", "-q", "--author", author, "-m", message)
        return _git(path, "rev-parse", "--short", "HEAD").strip(), None
    except (subprocess.SubprocessError, OSError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        return None, f"git commit başarısız: {detail.strip()}"


def project_summary(requirement_id, base_dir=None) -> dict:
    """Panel ve demo için: proje klasöründeki dosyalar ve git geçmişi."""
    path = project_dir(requirement_id, base_dir)
    if not path.is_dir():
        return {"path": str(path), "exists": False, "files": [], "commits": []}
    files = sorted(
        str(p.relative_to(path).as_posix())
        for p in path.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(path).parts
    )
    commits = []
    if (path / ".git").is_dir() and git_available():
        try:
            log = _git(path, "log", "--reverse", "--format=%h%x1f%an%x1f%s")
        except (subprocess.SubprocessError, OSError):
            log = ""  # henüz commit yok
        for line in log.splitlines():
            sha, author, subject = line.split("\x1f", 2)
            commits.append({"commit": sha, "author": author, "message": subject})
    return {"path": str(path), "exists": True, "files": files, "commits": commits}
