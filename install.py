"""Install the bundled skills. Python 3.11+, standard library only."""
import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path


BASE = Path(__file__).resolve().parent
MAIN = "ahui-product-retouch"
REPAIR = "ahui-product-repair"
NAMES = (REPAIR, MAIN)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def codex_root():
    primary = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex") / "skills"
    shared = Path.home() / ".agents" / "skills"
    found = {root.resolve() for root in (primary, shared)
             if any((root / name).exists() for name in NAMES)}
    if len(found) > 1:
        raise SystemExit("检测到多个已有技能根目录，请核对宿主实际加载位置并使用 --skills-dir。")
    return next(iter(found), primary)


def installed_version(entry, name):
    body = entry.read_text(encoding="utf-8-sig")
    if not re.search(r"(?m)^name:\s*['\"]?" + re.escape(name) + r"['\"]?\s*$", body):
        raise SystemExit(f"目标目录已有其他内容，请核对位置：{entry.parent}")
    for line in body.splitlines():
        if line.startswith(("description:", "# ", "version:")):
            match = re.search(r"(?i)(?:\b[Vv]|版本\s*|^version:\s*['\"]?)(\d+(?:\.\d+)*)", line)
            if match:
                return tuple(map(int, match[1].split(".")))
    return ()


def stage(name, dest, manifest, adapter):
    source = BASE / "skills" / name
    shutil.copytree(source, dest)
    expected = manifest["files"][name].copy()
    actual = {p.relative_to(dest).as_posix(): digest(p) for p in dest.rglob("*") if p.is_file()}
    if actual != expected:
        raise SystemExit(f"包内文件校验失败：{name}")
    if adapter:
        entry = dest / "SKILL.md"
        raw = entry.read_bytes()
        header = re.match(rb"(?:\xef\xbb\xbf)?---\r?\n.*?\r?\n---\r?\n", raw, re.S)
        if not header:
            raise SystemExit(f"入口文件格式异常：{name}")
        pos = header.end()
        entry.write_bytes(raw[:pos] + b"\n" + adapter + b"\n" + raw[pos:])
        expected["SKILL.md"] = digest(entry)
    return expected


def install(root, other):
    root = root.expanduser().resolve()
    if root == BASE or root.is_relative_to(BASE / "skills"):
        raise SystemExit("请选择宿主的持久技能根目录。")
    manifest = json.loads((BASE / "manifest.json").read_text(encoding="utf-8"))
    rules = BASE / "HOST.md"
    if digest(rules) != manifest["host_rules_sha256"]:
        raise SystemExit("宿主接口规则校验失败。")
    adapter = rules.read_bytes() if other else None
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".ahui-product-retouch-install.lock"
    try:
        lock.mkdir()
    except FileExistsError:
        raise SystemExit(f"安装锁已存在。先检查有无进行中的安装：{lock}")
    temp = None
    preserve = False
    try:
        temp = Path(tempfile.mkdtemp(prefix=".ahui-install-", dir=root))
        changed = []
        results = {}
        for name in NAMES:
            target = root / name
            expected = stage(name, temp / name, manifest, adapter)
            entry = target / "SKILL.md"
            if target.is_symlink() or (target.exists() and target.resolve() != target):
                raise SystemExit(f"请使用宿主管理的真实技能位置：{target}")
            if target.exists():
                if not entry.is_file():
                    raise SystemExit(f"无法确认已有目录归属：{target}")
                version = installed_version(entry, name)
                release = tuple(map(int, manifest["version"].split("."))) if name == MAIN else ()
                width = max(len(release), len(version))
                if version + (0,) * (width - len(version)) > release + (0,) * (width - len(release)):
                    results[name] = "保留已有较高版本"
                    continue
                if all((target / key).is_file() and digest(target / key) == value
                       for key, value in expected.items()):
                    results[name] = "同版完整，已跳过"
                    continue
            changed.append(name)
            results[name] = "已更新" if target.exists() else "已安装"

        moved, placed = [], []
        try:
            for name in changed:
                target = root / name
                if target.exists():
                    target.rename(temp / ("previous-" + name))
                    moved.append(name)
                (temp / name).rename(target)
                placed.append(name)
        except BaseException:
            preserve = True
            for name in reversed(placed):
                (root / name).rename(temp / name)
            for name in reversed(moved):
                (temp / ("previous-" + name)).rename(root / name)
            preserve = False
            raise
        for name in NAMES:
            print(f"{results[name]}  {root / name}")
    finally:
        try:
            if temp is not None and not preserve:
                shutil.rmtree(temp)
            elif preserve:
                print(f"保留安装现场供恢复：{temp}")
        finally:
            if not preserve:
                lock.rmdir()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", choices=("codex", "other"), default="codex")
    parser.add_argument("--skills-dir", type=Path, help="宿主已注册的技能根目录")
    args = parser.parse_args()
    if args.host == "other" and args.skills_dir is None:
        parser.error("非 Codex 宿主需传入实际 --skills-dir")
    install(args.skills_dir or codex_root(), args.host == "other")
