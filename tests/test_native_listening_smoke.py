"""Run the teacher's local-audio entry point with the speech sample supplied by whisper.cpp."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

from audio_wiring import wire_audio
from listening_boundaries import inspect
from listening_pipeline import installed_cpp_model
from platform_tools import find_tool
from preferences import DEFAULTS
from task_contract import material_records


class OriginalRecordingSmoke(unittest.TestCase):
    def test_raw_speech_to_distinct_playable_question_clips(self):
        model = installed_cpp_model()
        if not model or not find_tool('ffmpeg') or not find_tool('ffprobe'):
            self.skipTest('本机缺少 whisper.cpp、模型或 FFmpeg')
        sample = Path(os.environ.get('WHISPER_CPP_SAMPLE') or model.parent.parent / 'jfk.wav')
        if not sample.is_file():
            self.skipTest('本机没有 whisper.cpp 随附的 jfk.wav 语音样例')
        if hashlib.sha256(sample.read_bytes()).hexdigest() != '59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e':
            self.skipTest('样例录音版本不同，无法用于本次已知语音的回归')
        groups = [
            ('And so, my fellow Americans.', 'my fellow Americans'),
            ('Ask not what your country can do for you. Ask what you can do for your country.',
             'what you can do for your country')
        ]
        document = {'sections': []}
        for n, (script, quote) in enumerate(groups, 1):
            document['sections'].append({
                'id': f'L{n}', 'kind':'listening', 'paragraphs':[{'id':f'p{n}', 'text':script}],
                'questions':[{'id':str(n), 'evidence':[{'paragraph_id':f'p{n}', 'quote':quote}]}]})
        with tempfile.TemporaryDirectory(prefix='英语 听力-') as temp:
            work = Path(temp)
            audio = work/'课堂 原音.wav'
            audio.write_bytes(sample.read_bytes())
            plan = {'confirmed':True,'task_id':'speech-smoke','teacher_response':'用本机样例做两题逐题听力',
                    'mode':'intensive','sections':'listening','features':{k:False for k in DEFAULTS},
                    'materials':material_records(['audio='+str(audio)])}
            for name, data in [('exam.json',document), ('plan.json',plan),
                               ('ledger.json', {'sources':plan['materials'], 'sections':document['sections']})]:
                (work/name).write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            def invoke(*args):
                command = [sys.executable, str(ROOT/'scripts/listening_pipeline.py'), *map(str, args)]
                result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', timeout=180)
                self.assertEqual(result.returncode, 0, (result.stderr+'\n'+result.stdout)[-2000:])
                return json.loads(result.stdout)
            run = invoke('run','--audio',audio,'--exam',work/'exam.json','--plan',work/'plan.json',
                         '--source-ledger',work/'ledger.json','--out',work/'run')
            self.assertEqual(run['stages'][-1]['checked_question_ids'], ['1','2'])
            cut = invoke('cut','--audio',audio,'--manifest',work/'run/cuts-candidates.json',
                         '--out',work/'bundle')
            self.assertEqual(cut['status'],'cuts_machine_checked')
            wire_audio(document, work, work/'bundle')
            checks = inspect(document, work)['sections']
            self.assertEqual([r['status'] for r in checks], ['machine_checked']*2)
            first, second = (r['question_clips'][0] for r in checks)
            self.assertLessEqual(first['end'], second['start'])
            self.assertNotEqual(first['clip_sha256'], second['clip_sha256'])
