"""衛生: 架空の社名だけ・API キーなし・メールアドレスなし・制作者の所属を出さない・架空の明示。"""
import os
import re

KIT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN_EXTS = {".py", ".json", ".jsonl", ".md", ".txt", ".ini"}
SKIP_DIRS = {"__pycache__", ".git", "runs", "replays", ".pytest_cache"}
SKIP_FILES = {"test_hygiene.py"}          # この検査自身は検知語を定義するので外す
ALLOWED_COMPANIES = {"株式会社ホオズキ技研"}


def _files():
    for r, dirs, files in os.walk(KIT_ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in files:
            if fn not in SKIP_FILES and os.path.splitext(fn)[1].lower() in SCAN_EXTS:
                yield os.path.join(r, fn)


def _read(p):
    try:
        return open(p, encoding="utf-8").read()
    except (OSError, UnicodeDecodeError):
        return ""


def test_only_fictional_company_names():
    # 社名はカタカナ＋漢字 (ひらがなは助詞なので社名に含めない)
    pat = re.compile(r"株式会社[ァ-ヶー]+[一-龥]{0,4}|[ァ-ヶー一-龥]+株式会社|合同会社[ァ-ヶー一-龥]+")
    found = {m.group(0) for p in _files() for m in pat.finditer(_read(p))}
    assert found <= ALLOWED_COMPANIES, found - ALLOWED_COMPANIES


def test_no_api_keys():
    assert not [p for p in _files() if re.search(r"sk-ant-[A-Za-z0-9]", _read(p))]


def test_no_email_addresses():
    pat = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    assert not [(p, m.group(0)) for p in _files() for m in pat.finditer(_read(p))]


def test_no_author_affiliation():
    # 作者の所属は公開物に書かない。照合する語はキットの外のファイル (1 行 1 語) から読む。無ければ飛ばす
    path = os.environ.get("KIT_PRIVATE_WORDS", os.path.expanduser("~/.kit_private_words.txt"))
    if not os.path.exists(path):
        return
    words = [w.strip() for w in open(path, encoding="utf-8") if w.strip()]
    assert not [(p, w) for p in _files() for w in words if w in _read(p)]


def test_fictional_notice_present():
    for rel in ("README.md", os.path.join("data", "README.md"), os.path.join("scoring", "gold", "README.md")):
        assert "架空" in _read(os.path.join(KIT_ROOT, rel)), rel


def test_kit_is_stdlib_only():
    allowed_third_party = {"claude_agent_sdk", "anthropic"}      # 本物のモデルの経路だけ (関数の中で import)
    imp = re.compile(r"^(?:from|import)\s+([A-Za-z_][\w]*)", re.M)
    for p in _files():
        if not p.endswith(".py"):
            continue
        for mod in imp.findall(_read(p)):
            assert mod in allowed_third_party or mod in {
                "evo", "scoring", "experiment", "tests", "build_data", "pytest", "conftest", "__future__",
            } or __import__("importlib").util.find_spec(mod) is not None, (p, mod)
