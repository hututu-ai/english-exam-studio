"""Check delivered listening groups against the recording, timed transcript and paper."""
import json
import math
import re
import subprocess
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

from audio import probe, run
from audio_wiring import sha256
from platform_tools import ffmpeg_bin
from section_kinds import is_listening

DOTTED_ABBREVIATION = re.compile(r"(?<!\w)(?ai:ph\.d|[a-z](?:\.[a-z])+)(?!\w)")
WORDS = re.compile(DOTTED_ABBREVIATION.pattern + r"|[^\W_]+(?:['’][^\W_]+)*")
SPEAKER = re.compile(r'^\s*(?:W|M|Woman|Man):\s*', re.I | re.M)


def normalize_abbreviations(text):
    """Unify Ph.D./PhD and U.S./US while preserving sentence punctuation and numbers."""
    return DOTTED_ABBREVIATION.sub(lambda match: match[0].replace('.', ''), text)


def tokens(text):
    return WORDS.findall(normalize_abbreviations(text).lower().replace('’', "'"))


def check_window(paragraphs, transcript_rows, start, end):
    if not all(type(n) in (int, float) and math.isfinite(n) for n in (start, end)) or not 0 <= start < end:
        raise ValueError('题组时间窗无效，先重新定位本段')
    text = ' '.join(SPEAKER.sub('', p['text']) for p in paragraphs)
    words = list(WORDS.finditer(text))
    if len(words) < 3:
        raise ValueError('本题组缺少足以定位首尾的听力原文')
    selected = []
    previous = -1
    for row in transcript_rows:
        a, b = row['start'], row['end']
        if not all(type(n) in (int, float) and math.isfinite(n) for n in (a, b)) or not 0 <= a < b:
            raise ValueError('时间转写的区间或顺序有误，请重新对齐')
        if b > start + 0.001 and a < end - 0.001:
            if a < previous:
                raise ValueError('当前题组转写行重叠或乱序，请先重新对齐本组')
            previous = b
            selected.append(row)
    if not selected or selected[0]['start'] < start - 0.001 or selected[-1]['end'] > end + 0.001:
        raise ValueError('切点截断了转写行或没有有效转写，请重定位本段')
    if selected[0]['start'] - start > 0.51 or end - selected[-1]['end'] > 0.51:
        raise ValueError('切点与首尾转写相距过远，请缩小时间窗')
    spoken = ' '.join(SPEAKER.sub('', r['text']) for r in selected)
    if tokens(text) != tokens(spoken):
        raise ValueError('本段时间转写与原文未逐词对齐，请重新定位差异')
    n = min(6, len(words))
    return {'opening_quote': text[words[0].start():words[n-1].end()],
            'closing_quote': text[words[-n].start():words[-1].end()]}


def check_wav(full, clip, start, end):
    with wave.open(str(full), 'rb') as source, wave.open(str(clip), 'rb') as actual:
        if source.getparams()[:3] != actual.getparams()[:3] or source.getcomptype() != 'NONE' or actual.getcomptype() != 'NONE':
            raise ValueError('WAV 采样格式不同，不能逐帧核验该切片')
        rate, width = source.getframerate(), source.getsampwidth()
        left, right = round(start * rate), round(end * rate)
        if not 0 <= left < right <= source.getnframes() or right-left != actual.getnframes():
            raise ValueError('WAV 实际帧数与原音时间窗不符')
        source.setpos(left)
        frames = right - left
        has_signal = False
        while frames:
            count = min(frames, 65536)
            block = source.readframes(count)
            if len(block) != count * width * source.getnchannels() or actual.readframes(count) != block:
                raise ValueError('WAV 内容与原音相同时间窗不一致，请重切本段')
            silence = 128 if width == 1 else 0
            has_signal |= block.count(silence) != len(block)
            frames -= count
        if not has_signal:
            raise ValueError('当前窗口全为静音，无法确认实际语音边界')
    return 'pcm_frames'


def encode_playback_mp3(source, destination, encoder):
    """Create the complete, browser-compatible copy of a recording."""
    try:
        result = subprocess.run([encoder, '-nostdin', '-y', '-v', 'error', '-i', str(source),
                                 '-map', '0:a:0', '-map_metadata', '-1', '-c:a', 'libmp3lame',
                                 '-b:a', '128k', str(destination)], capture_output=True, timeout=180)
    except subprocess.TimeoutExpired as error:
        raise ValueError('兼容音频转换超过 180 秒，已停止') from error
    if result.returncode:
        raise ValueError('兼容音频转换失败：' + result.stderr.decode(errors='replace')[-2000:])


@lru_cache(maxsize=8)
def playback_digest(source, source_hash, encoder):
    """The source digest in the key prevents stale matches when a file is replaced."""
    with tempfile.TemporaryDirectory(prefix='exam-playback-') as directory:
        expected = Path(directory) / 'full.mp3'
        encode_playback_mp3(source, expected, encoder)
        return sha256(expected)


@lru_cache(maxsize=64)
def encoded_window(full, source_hash, start, end, encoder):
    """Recreate audio.cut's MP3. Its source hash invalidates changed input bytes."""
    from audio import CLIP_MP3_ARGS
    with tempfile.TemporaryDirectory(prefix='exam-window-') as temp:
        expected = Path(temp) / 'reference.mp3'
        run([encoder, '-nostdin','-v','error','-threads',2,'-ss',start,'-i',full,'-t',round(end-start,3),
             '-map','0:a:0',*CLIP_MP3_ARGS,expected], timeout=120)
        volume = run([encoder,'-nostdin','-hide_banner','-i',expected,'-af','volumedetect','-f','null','-'],
                     timeout=60, include_stderr=True)
        match = re.search(r'max_volume:\s*(-?[\d.]+) dB', volume)
        if not match or float(match[1]) <= -90:
            raise ValueError('当前窗口无可测语音信号，请检查原音或切点')
        return sha256(expected)



def compare_clip(full, clip, start, end, source_hash, clip_hash):
    if full.suffix.lower() == clip.suffix.lower() == '.wav':
        return check_wav(full, clip, start, end)
    if clip.suffix.lower() == '.mp3':
        if encoded_window(full, source_hash, start, end, ffmpeg_bin()) != clip_hash:
            raise ValueError('切片内容与按原音时间窗重建的 MP3 不一致，请重切本段')
        return 'reencoded_mp3_sha256'
    raise ValueError('此切片格式无法和原音逐帧比对，请按原音区间重切')


def question_checks(section, raw_rows, start, end, full, full_hash, duration, resource, digest):
    from listening_pipeline import check_aligned_group, question_contexts
    questions = [q for q in section.get('questions', []) if
                 (q.get('audio_context') or {}).get('verification_mode') == 'machine_checked']
    if not questions:
        return []
    alignment = section['audio_alignment']
    group = {'id':section['id'],'start':start,'end':end,'words':alignment.get('words',[]),
             'text':' '.join(SPEAKER.sub('',p['text']) for p in section['paragraphs'])}
    check_aligned_group(section, group, raw_rows, duration(full))
    candidates = question_contexts({'sections':[{**section,'questions':questions}]}, {'segments':[group]})
    if candidates['issues']:
        raise ValueError('逐题边界需重新定位：'+'；'.join(candidates['issues']))
    by_id = {r['id']:r for r in candidates['segments']}
    results = []
    for question in questions:
        qid = str(question['id'])
        ctx = question['audio_context']
        row = by_id.get('Q'+qid)
        try:
            if not row or ctx.get('evidence_quotes') != row['evidence_quotes'] or ctx.get('context') != row['context']:
                raise ValueError('引文和句子范围与该题重新定位的结果不符')
            if ctx.get('full_start') != row['start'] or ctx.get('full_end') != row['end']:
                raise ValueError('切点与依据逐词时间重新定位的结果不符')
            a, b = row['start'], row['end']
            if abs((start+ctx['start'])-a) > .001 or abs((start+ctx['end'])-b) > .001:
                raise ValueError('题组内时间与原音绝对时间不符')
            clip = resource(question.get('audio'), '逐题音频')
            if abs(duration(clip)-(b-a)) >= .25:
                raise ValueError('逐题音频实测时长与证据区间不符')
            clip_hash = digest(clip)
            method = compare_clip(full, clip, a, b, full_hash, clip_hash)
            results.append({'question_id':qid,'start':a,'end':b,'clip_sha256':clip_hash,'comparison':method})
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f'第 {qid} 题：{error}') from error
    return results


def machine_claim(section):
    return ((section.get('audio_alignment') or {}).get('boundary') == 'machine_checked'
            or any((q.get('audio_context') or {}).get('verification_mode') == 'machine_checked'
                   for q in section.get('questions') or []))


def inspect(document, base, *, confined=True):
    """Only raw build inputs may live alongside the base directory."""
    root = Path(base).resolve()
    digest = lru_cache(maxsize=None)(sha256)
    duration = lru_cache(maxsize=None)(probe)

    @lru_cache(maxsize=None)
    def transcript(path):
        return json.loads(path.read_text(encoding='utf-8'))

    def resource(name, label):
        path = (root / (name or '')).resolve()
        if (confined and root not in path.parents) or not path.is_file():
            raise ValueError('缺少可访问的'+label)
        return path

    sections = []
    for section in document.get('sections', []):
        if not is_listening(section):continue
        row = {'section_id':str(section['id']), 'status':'needs_alignment'}
        sections.append(row)
        alignment = section.get('audio_alignment') or {}
        if alignment.get('mode') == 'unsegmented' or section.get('audio_scope') == 'full_paper':
            row.update(status='not_segmented', reason='当前交付使用整卷原音，没有独立题组切点')
            continue
        try:
            playable = resource(document.get('full_audio'), '整卷播放录音')
            full = playable
            if document.get('full_audio_source'):
                full = resource(document['full_audio_source'], '转码前的整卷原音')
                if playable != full and digest(playable) != playback_digest(full, digest(full), ffmpeg_bin()):
                    raise ValueError('整卷播放录音与转码前的原音不符，请重新生成播放副本')
            clip = resource(section.get('audio'), '题组切片')
            evidence = resource(alignment.get('transcript_file'), '同源时间转写')
            source_hash, transcript_hash = digest(full), digest(evidence)
            if transcript_hash != alignment.get('transcript_sha256'):
                raise ValueError('转写文件与登记指纹不符，请重新关联本卷转写')
            data = transcript(evidence)
            if data.get('source_audio_sha256') != source_hash:
                raise ValueError('转写与当前整卷原音指纹不符，请重新对齐')
            if data.get('issues') or (data.get('fingerprint') or {}).get('plan') or any('alignment_text' in r for r in data.get('segments') or []):
                raise ValueError('请使用独立、完整的同源时间转写来核对原文')
            start, end = alignment.get('full_start'), alignment.get('full_end')
            paragraphs = section.get('paragraphs') or []
            anchors = check_window(paragraphs, data.get('segments') or [], start, end)
            original = tokens(' '.join(SPEAKER.sub('', p['text']) for p in paragraphs))
            for key in ('opening_quote','closing_quote'):
                if alignment.get(key):
                    quoted = tokens(alignment[key])
                    edge = original[:len(quoted)] if key == 'opening_quote' else original[-len(quoted):]
                    if not quoted or edge != quoted:
                        raise ValueError('登记的首尾引文偏离本段边界，请重新提取')
            if end > duration(full) + 0.025 or abs(duration(clip) - (end-start)) >= 0.25:
                raise ValueError('切片实测时长或时间窗与原音不符，请重切本段')
            clip_hash = digest(clip)
            method = compare_clip(full, clip, start, end, source_hash, clip_hash)
            checks = question_checks(section, data['segments'], start, end, full, source_hash, duration, resource, digest)
            if checks:row['question_clips'] = checks
            row.update(status='machine_checked', reason='同源时间转写逐词匹配，切片内容、时长及首尾均吻合',
                       start=start, end=end, full_audio_sha256=source_hash, clip_sha256=clip_hash,
                       transcript_sha256=transcript_hash, comparison=method, **anchors)
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, OSError, EOFError, wave.Error, subprocess.SubprocessError) as error:
            row['reason'] = str(error) or '听力证据不完整，请重新生成本段对齐记录'
    previous = None
    for row in sections:
        if row['status'] != 'machine_checked':continue
        if previous and row['start'] < previous['end']:
            reason = f"{previous['section_id']} 与 {row['section_id']} 两题组时间窗重叠或顺序有误，请复核两段定位"
            previous.update(status='needs_alignment', reason=reason)
            row.update(status='needs_alignment', reason=reason)
        previous = row
    return {'version':1, 'sections':sections}
