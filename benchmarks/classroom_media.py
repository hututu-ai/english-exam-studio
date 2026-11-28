"""Measure shared images and recording reads using synthetic classroom materials.

Run this script twice, passing the before and after repository directories.
Only the Python standard library and the selected checkout's own modules are used.
"""
import argparse
import contextlib
import io
import json
from pathlib import Path
import random
import struct
import sys
import tempfile
from unittest.mock import patch
import wave
import zlib


def write_scan(path, seed):
    """A reproducible 800 × 600 RGB page. Noise keeps the two test scans sizable."""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    rng = random.Random(seed)
    rows = b''.join(b'\0' + rng.randbytes(800 * 3) for _ in range(600))
    header = struct.pack('>IIBBBBB', 800, 600, 8, 2, 0, 0, 0)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def lesson_size(work):
    import build
    import make_browser_fixture as fixture

    doc = fixture.paper_document(work)
    pages = ['page-0.png', 'page-1.png']
    for seed, name in enumerate(pages):
        write_scan(work / name, seed)
    for section in doc['sections']:
        section['origin'] = {'exam_page': 1, 'page_images': pages.copy(), 'publication_status': '未确认原始出版来源'}
    source, ledger = fixture.write_paper(work, doc)
    out = work / 'lesson'
    with contextlib.redirect_stdout(io.StringIO()):
        build._render(source, out, ledger)
    return (out / 'index.html').stat().st_size


def write_wav(path, sample_bytes):
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        stream.writeframes(bytes(sample_bytes))


def recording_reads(work):
    import quality_gate

    full = work / 'full.wav'
    write_wav(full, 24 * 1024 * 1024)
    sections = []
    for group in range(10):
        questions = []
        for number in (2 * group + 1, 2 * group + 2):
            name = f'Q{number}.wav'
            write_wav(work / name, 64000)
            questions.append({'id': str(number), 'stem': 'Which activity?', 'options': {'A': 'Reading', 'B': 'Writing'},
                              'answer': 'A', 'audio': name})
        sections.append({'id': f'L{group + 1}', 'kind': 'listening', 'questions': questions, 'audio': full.name,
                         'paragraphs': [{'id': f'p{group}', 'text': 'Do you enjoy reading books?'}],
                         'audio_alignment': {'mode': 'unsegmented'}})

    ledger = work / 'source-ledger.json'
    source = {'role': 'audio', 'path': full.name, 'sha256': quality_gate.digest(full)}
    ledger.write_text(json.dumps({'sources': [source], 'sections': sections}), encoding='utf-8')
    exam = {'sections': sections, 'full_audio': full.name}
    with patch.object(quality_gate, 'digest', wraps=quality_gate.digest) as fingerprints:
        report = quality_gate.audit_exam(exam, work, ledger)
    if report['errors']:
        raise ValueError(report['errors'])
    return sum(call.args[0] == full for call in fingerprints.call_args_list)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout', type=Path, nargs='?', default=Path(__file__).resolve().parents[1])
    repo = parser.parse_args().checkout.resolve()
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(repo / 'scripts'), str(repo / 'tests')]
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp).resolve()
        size = lesson_size(work / 'images')
        audio = work / 'audio'
        audio.mkdir()
        print(f'html_bytes={size} full_audio_sha256_reads={recording_reads(audio)}')
