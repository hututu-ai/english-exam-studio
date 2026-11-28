#!/usr/bin/env python3
"""Build the WorkBuddy marketplace installer and enforce its expanded-size limit."""
import argparse
import gzip
import json
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile

from package_skill import package, shipped_files, write_sums

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'https://github.com/hututu-ai/english-exam-studio'
MAX_EXPANDED = 3 * 1024 * 1024
MAX_ARCHIVE = 3_000_000


def build_channel(root, out, source_ref='HEAD'):
    root, out = Path(root).resolve(), Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    raw = f'https://raw.githubusercontent.com/hututu-ai/english-exam-studio/{source_ref}'
    with tempfile.TemporaryDirectory(prefix='workbuddy-package-', dir=out.parent) as temp:
        stage = Path(temp) / 'skill'
        for source in shipped_files(root):
            relative = source.relative_to(root)
            if relative.parts[:2] == ('docs', 'images'):
                continue
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if relative.as_posix() == 'assets/offline-dictionary.json':
                target.with_suffix('.json.gz').write_bytes(gzip.compress(source.read_bytes(), mtime=0))
            elif relative.as_posix() == 'docs/VERIFICATION.md':
                url = f'{REPOSITORY}/blob/{source_ref}/docs/VERIFICATION.md'
                target.write_text(f'# 历史验证记录\n\n[查看完整版本记录]({url})。\n', encoding='utf-8')
            elif relative.as_posix() in ('README.md', 'docs/PRODUCT.md'):
                text = source.read_text(encoding='utf-8')
                prefix = 'docs/images/' if relative.name == 'README.md' else 'images/'
                text = text.replace(']('+prefix, f']({raw}/docs/images/')
                target.write_text(text, encoding='utf-8')
            else:
                shutil.copy2(source, target)
        candidate = Path(temp) / 'artifact' / out.name
        result = package(stage, candidate)
        with ZipFile(candidate) as zipped:
            expanded = sum(entry.file_size for entry in zipped.infolist())
        packed = candidate.stat().st_size
        if expanded > MAX_EXPANDED or packed > MAX_ARCHIVE:
            raise ValueError(f'WorkBuddy 技能包超限：展开 {expanded} 字节，ZIP {packed} 字节')
        candidate.replace(out)
        sums = write_sums(out, result['sha256'])
        return {**result, 'root': str(root), 'zip': str(out), 'sha256sums': str(sums),
                'expanded_bytes': expanded, 'archive_bytes': packed}


if __name__ == '__main__':
    from platform_tools import force_utf8
    force_utf8()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out')
    parser.add_argument('--source-ref', default='HEAD', help='GitHub revision that contains the public images and verification history')
    args = parser.parse_args()
    print(json.dumps(build_channel(ROOT, args.out, args.source_ref), ensure_ascii=False, indent=2))
