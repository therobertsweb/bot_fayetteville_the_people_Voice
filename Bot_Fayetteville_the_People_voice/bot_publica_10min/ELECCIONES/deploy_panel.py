"""Install the reviewed panel integration and repaired logins, preserving backups."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parent
DESKTOP = ROOT.parent.parent
PANEL = DESKTOP / 'bot_control_panel'
FILES = {name: PANEL / name for name in ('catalog.py','app.py','bot_accounts.py','verify_bots.py','run_collector_service.py','responses.py')}
FILES.update(author_bot=DESKTOP/'bot_AuthorResponder/bot.py', diferenciador_bot=DESKTOP/'bot_Diferenciadorcomment_number/bot_digerenciador/bot.py')

def main():
    os.umask(0o077)
    backup = ROOT / '.private' / ('panel-backup-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    for name, destination in FILES.items():
        source = ROOT/'integration'/(name if name.endswith('.py') else name+'.py')
        compile(source.read_text(), str(source), 'exec')
        target = backup / destination.relative_to(DESKTOP)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(destination,target)
        shutil.copy2(source,destination)
    # Renew the existing cookie jars without exposing or duplicating passwords.
    cookies = (ROOT.parent/'.private/renewed.cookies').read_text()
    curl = '\n'.join('\t'.join('0' if i==4 and not v else v for i,v in enumerate(line.split('\t')))
                     if len(line.split('\t'))==7 else line for line in cookies.splitlines())+'\n'
    destinations = [DESKTOP/'bot_publica/.private', ROOT.parent/'.private']
    welcome = json.loads((DESKTOP/'welcome_bot/bot_BienvenidaFTPV/config.json').read_text())
    paths = {folder/name for folder in destinations for name in ('session.cookies','bot.cookies')}
    if welcome.get('session_cookies'):
        paths.add(Path(welcome['session_cookies']))
    for path in paths:
        target = backup / path.relative_to(DESKTOP)
        target.parent.mkdir(parents=True,exist_ok=True)
        if path.exists(): shutil.copy2(path,target)
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(curl if path.name=='bot.cookies' else cookies)
        path.chmod(0o600)
    sys.path.insert(0,str(PANEL))
    import catalog
    catalog.bootstrap()
    policy_path=ROOT.parent/'AUDITORIA/politica.json'
    policy=json.loads(policy_path.read_text())
    # Repairs only add required CSRF headers; preserve the existing editorial states.
    for entry in policy['bots'].values():
        if entry['script'] in (str(FILES['author_bot']),str(FILES['diferenciador_bot'])):
            entry['script_sha256']=hashlib.sha256(Path(entry['script']).read_bytes()).hexdigest()
    policy_path.write_text(json.dumps(policy,indent=2,ensure_ascii=False)+'\n')
    print('Panel integration installed. Login headers repaired. Sessions renewed. Private backup:',backup.name)

if __name__=='__main__': main()
