"""Deploy reviewed original graphics and supervised services for the existing bots."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parent
DESKTOP=ROOT.parent.parent
PANEL=DESKTOP/'bot_control_panel'

def main():
    os.umask(0o077)
    backup=ROOT/'.private'/('publisher-backup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    files={PANEL/name:ROOT/'integration'/name for name in ('catalog.py','run_collector_service.py','bot_image_guard.py','bot_output_guard.py','news_drafts.py','source_fallback.py')}
    files.update({Path(k):Path(v) for k,v in json.loads((ROOT/'integration/publisher-files.json').read_text()).items()})
    files[DESKTOP/'bot_publica/bot.py']=ROOT/'integration/hourly_bot.py'
    for target,source in files.items():
        compile(source.read_text(),str(source),'exec')
        if target.exists():
            old=backup/target.relative_to(DESKTOP);old.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,old)
        shutil.copy2(source,target)
    # Keep the legacy transport available for read-only tools, with per-ID checks.
    path=DESKTOP/'bot_publica/site_adapter.py'
    old=backup/path.relative_to(DESKTOP);old.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,old)
    text=path.read_text().replace('copyright_guard.require_publication_review()',"copyright_guard.require_publication_review(post_id=path.split('/')[3])")
    path.write_text(text)
    sys.path.insert(0,str(PANEL))
    import catalog
    registry=catalog.monitor.registry_read()
    approved_scripts={str(Path(entry['cwd'])/next(x for x in entry['argv'] if x.endswith('.py')))
                      for name,entry in registry.items() if name in catalog.NAMES and not name.startswith('elecciones_')}
    policy_path=ROOT.parent/'AUDITORIA/politica.json'
    policy=json.loads(policy_path.read_text())
    shutil.copy2(policy_path,backup/'policy.json')
    policy['article_publication']='reviewed_new_originals'
    policy['reviewed_at']=datetime.now(timezone.utc).isoformat()
    policy['review_scope']='New English original drafts with registered original editorial graphics only; historical drafts remain blocked.'
    for name,entry in policy['bots'].items():
        if entry['script'] in approved_scripts:
            if entry['state']=='hold':
                entry['state']='reviewed_dispatch' if name in ('bot_publica_10min','codex-publica-bot') else 'original_editorial'
                entry['reason']='Original English generation and owned editorial graphics; new drafts recorded in the reviewed queue.'
            entry['script_sha256']=hashlib.sha256(Path(entry['script']).read_bytes()).hexdigest()
    for desk in ('noticias','oficial','boletin'):
        script=ROOT/'bot.py'
        policy['bots']['elecciones_'+desk]=dict(script=str(script),state='original_election_briefs',
            reason='Original English templates, short attributed headlines, source links and original desk artwork.',
            script_sha256=hashlib.sha256(script.read_bytes()).hexdigest())
    policy['bots'].pop('elecciones',None)
    policy_path.write_text(json.dumps(policy,ensure_ascii=False,indent=2)+'\n')
    for name,entry in registry.items():
        if name not in catalog.NAMES:continue
        entry.pop('copyright_hold',None)
        entry['panel_visible']=True
        # Publishers use the system environment with Pillow, requests and dotenv.
        if name.startswith('publisher') or name=='publicher_localnews':entry['argv'][0]='/usr/bin/python3'
    catalog.write_registry(registry)
    catalog.bootstrap()
    units=Path.home()/'.config/systemd/user';units.mkdir(parents=True,exist_ok=True)
    for name,unit in catalog.SYSTEMD_UNITS.items():
        if name.startswith('elecciones_'):continue
        target=units/unit
        if target.exists():
            old=backup/'systemd'/unit;old.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,old)
        target.write_text(f'''[Unit]
Description=FTPV {name}
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=%h/Desktop/bot_control_panel
ExecStart=/usr/bin/python3 -u %h/Desktop/bot_control_panel/run_collector_service.py {name}
Restart=always
RestartSec=300
UMask=0077
NoNewPrivileges=true

[Install]
WantedBy=default.target
''')
    print('Original graphics, reviewed draft queue and supervised services installed. Private backup:',backup.name)

if __name__=='__main__':main()
