#!/usr/bin/env python3
"""Package a checked lesson, binding browser evidence to the exact HTML bytes."""
import argparse, hashlib, json, tempfile, zipfile
from pathlib import Path
from verify_output import verify_output
from audio_wiring import sha256
from qa_report import check as qa_check
from platform_tools import explain_error,force_utf8

def package(output, destination, allow_unchecked=False):
    out=Path(output).resolve();dest=Path(destination).resolve()
    if dest==out or out in dest.parents:raise ValueError('ZIP 必须放在输出文件夹外，避免递归打包')
    verified=verify_output(out)
    digest=verified['html_sha256']
    evidence=out/'browser-check.json'
    report=json.loads(evidence.read_text(encoding='utf-8')) if evidence.exists() else {}
    browser_ok=report.get('status')=='passed' and report.get('html_sha256')==digest and bool(report.get('checks')) and all(isinstance(c,dict) and c.get('status')=='passed' for c in report['checks']) and not report.get('errors') and bool(report.get('engine')) and report.get('media_sha256',{})==verified['resource_sha256']
    qa=qa_check(out)
    passed=browser_ok and qa['status']=='ok'
    if not passed and not allow_unchecked:
        reasons=[]
        if not browser_ok:reasons.append('缺少与当前 HTML 对应的浏览器点击验收；先运行 browser_check.cjs 或宿主浏览器验收')
        if qa['status']!='ok':reasons.append('人工复核清单未完成——'+'；'.join(qa.get('problems',[])[:3])+'（用 scripts/qa_report.py init/check 处理）')
        raise ValueError('；'.join(reasons)+'。无法完成时只可用 --allow-unchecked 交付待验收版')
    status='browser_checked' if passed else 'preview_only_browser_check_pending'
    skipped=report.get('skipped') or []
    delivery_text=json.dumps({'status':status,'html_sha256':digest,'browser_report':'browser-check.json' if passed else None,
        'browser_checks':{'passed':len(report.get('checks',[])),'skipped':len(skipped)},
        'browser_checks_skipped':[{'name':item.get('name'),'reason':item.get('reason')} for item in skipped],
        'qa_report':{'status':qa['status'],'items':qa.get('items',0),'concluded':qa.get('concluded',0),'problems':qa.get('problems',[])},
        'scope':'Checks apply only to this artifact; 跳过项表示功能未开启或本课件没有可测数据，未经验证，不能当作已通过；teaching accuracy and exact audio boundaries require source review.'},ensure_ascii=False,indent=2)
    delivery_bytes=delivery_text.encode('utf-8')
    dest.parent.mkdir(parents=True,exist_ok=True)
    # Verify a sibling temporary archive before replacing a teacher's previous ZIP.
    with tempfile.TemporaryDirectory(prefix='.lesson-zip-',dir=dest.parent) as temp:
        archive=Path(temp)/'lesson.zip'
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,strict_timestamps=False) as z:
            for path in sorted(out.rglob('*')):
                relative=path.relative_to(out)
                if path.is_symlink():raise ValueError('交付文件夹不能包含软链接：'+str(path))
                if not path.is_file() or any(part.startswith('.') for part in relative.parts):continue
                name=relative.as_posix()
                if name=='delivery-report.json':continue
                compressed=path.suffix.lower() in {'.jpg','.jpeg','.png','.gif','.webp','.mp3','.m4a','.aac','.ogg','.mp4','.zip'}
                z.write(path,name,zipfile.ZIP_STORED if compressed else zipfile.ZIP_DEFLATED)
            z.writestr('delivery-report.json',delivery_bytes)
        expected={'index.html':digest,**verified['resource_sha256']}
        with zipfile.ZipFile(archive) as z:
            for entry in z.infolist():
                check=hashlib.sha256() if entry.filename in expected else None
                with z.open(entry) as stream:
                    for block in iter(lambda:stream.read(1<<20),b''):
                        if check:check.update(block)
                if check and check.hexdigest()!=expected.pop(entry.filename):raise ValueError('ZIP 完整性检查失败')
            if expected:raise ValueError('ZIP 完整性检查失败')
        archive_digest=sha256(archive)
        (out/'delivery-report.json').write_bytes(delivery_bytes)
        archive.replace(dest)
    return {'status':status,'zip':str(dest),'html_sha256':digest,'zip_sha256':archive_digest}
if __name__=='__main__':
    force_utf8();p=argparse.ArgumentParser();p.add_argument('output');p.add_argument('zip');p.add_argument('--allow-unchecked',action='store_true');a=p.parse_args()
    try:print(json.dumps(package(a.output,a.zip,a.allow_unchecked),ensure_ascii=False))
    except (ValueError,OSError) as e:p.exit(1,'ERROR: '+explain_error(e)+'\n')
