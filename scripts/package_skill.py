#!/usr/bin/env python3
"""Maintainer: produce a complete installer and integrity inventory, no user-machine mutation."""
import argparse,hashlib,json,os,zipfile
from pathlib import Path
from check_install import check
from extract_package import parse_sums

PACKAGE_DIRS = {'agents', 'assets', 'docs', 'examples', 'references', 'scripts', 'tests'}
PACKAGE_ROOT_FILES = {'LICENSE', 'README.md', 'CONTRIBUTING.md', 'SKILL.md', 'THIRD_PARTY_NOTICES.md', 'VERSION', '一键体检.bat', '音频瘦身到20MB以内.bat'}
SKIP_DIRS = {'__pycache__', 'dist', 'work', 'node_modules', 'venv',
             'input', 'inputs', 'output', 'outputs', 'tmp'}

def write_sums(out,digest):
    """把这次产物的 SHA256 写进同目录的 SHA256SUMS.txt（`sha256sum -c` 格式，按文件名合并）。

    为什么必须有：`docs/UPDATE.md` 要求老师"下载同版 SHA256SUMS.txt 并用 scripts/extract_package.py
    核对"，但发布流程此前只产出 ZIP——那个文件得靠人手工补，漏一次老师就无法核对指纹。这里由打包
    脚本自己产出，格式与 `sha256sum` 一致；同目录已有旧版本条目时合并保留，便于多版本并存。
    """
    sums=out.parent/'SHA256SUMS.txt'
    rows=parse_sums(sums) if sums.is_file() else {}
    rows[out.name]=digest
    sums.write_text(''.join(f'{rows[name]}  {name}\n' for name in sorted(rows)),encoding='utf-8')
    return sums

def shipped_files(root):
    """随发布包发给老师的文件清单（不含 dist/、旧验收报告、清单自身与校验文件）。

    单独成一个函数是为了让别的检查复用同一份口径：静态闸门（tests/test_windows_portability.py）
    要扫的"交付包里的每个 Python 文件"必须和这里打包的文件是同一批，否则闸门会看着一个
    老师根本收不到的文件报错、或者漏掉真正发出去的文件。
    """
    root=Path(root).resolve()
    files = []
    for directory, dirs, names in os.walk(root):
        parent = Path(directory)
        if parent == root:
            dirs[:] = sorted(PACKAGE_DIRS.intersection(dirs))
            names = PACKAGE_ROOT_FILES.intersection(names)
        else:
            dirs[:] = sorted(name for name in dirs if not name.startswith('.') and name not in SKIP_DIRS)
        for name in sorted(names):
            path = parent / name
            if (name.startswith('.') or name in {'install-manifest.json', 'SHA256SUMS.txt'}
                    or path.suffix.lower() in {'.pyc', '.zip'}):
                continue
            if not path.is_symlink() and path.is_file():
                files.append(path)
    return files

def package(root,out):
    root=Path(root).resolve();out=Path(out).resolve()
    version=(root/'VERSION').read_text(encoding='utf-8').strip()
    lines=(root/'SKILL.md').read_text(encoding='utf-8').splitlines()
    header=lines[1:lines.index('---',1)] if lines[:1]==['---'] and '---' in lines[1:] else []
    versions=[line[len('version:'):].split('#',1)[0].strip() for line in header if line.startswith('version:')]
    if len(versions)!=1 or versions[0] not in (version, f'"{version}"', f"'{version}'"):
        raise ValueError(f'SKILL.md 顶部的 version 必须与 VERSION 文件一致：{version}')
    # dist/ 不进包；根目录的验收报告同样不进包——它是旧版残留，发出去会让老师误读（check_docs.py 也会报）。
    names=shipped_files(root)
    inventory={'version':version,'files':{p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(names)}}
    (root/'install-manifest.json').write_text(json.dumps(inventory,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    report=check(root)
    if report['status']!='complete':raise ValueError(report)
    out.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for p in names+[root/'install-manifest.json']:z.write(p,p.relative_to(root).as_posix())
    digest=hashlib.sha256(out.read_bytes()).hexdigest()
    sums=write_sums(out,digest)
    return {**report,'zip':str(out),'sha256':digest,'sha256sums':str(sums)}
if __name__=='__main__':
    from platform_tools import force_utf8
    force_utf8()
    p=argparse.ArgumentParser();p.add_argument('out');a=p.parse_args();print(json.dumps(package(Path(__file__).resolve().parents[1],a.out),ensure_ascii=False,indent=2))
