"""Recover interrupted real native result; verify immutable staged data independently."""
import pathlib,json,hashlib,sqlite3,sys,subprocess,time
E=pathlib.Path(__file__).parent
sys.path.insert(0,str(E));import ax
text=(E/'continuation-10-native-result-ax.txt').read_text()
start=text.index('{\n  "test_only_devtools"')
result,_=json.JSONDecoder().raw_decode(text[start:])
checks={}
for label in ['typed_inventory','reopened_inventory']:
 r=result[label]
 checks[label+'_restricted']=r['health']['runtime_enabled'] is False and r['health']['mode']=='review' and r['activation_allowed'] is False
 checks[label+'_inventory']=len(r['projects'])==2 and len(r['context'])==1 and r['tables']['sessions']['row_count']==1
checks['reopen_distinct_boot']=result['typed_inventory']['health']['boot_id']!=result['reopened_inventory']['health']['boot_id']
checks['close_reopen']=result['close_reopen'] is True
before=json.loads((E/'continuation-preservation-before.json').read_text())
after={p:hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() for p in before}
checks['all_six_files_preserved']=before==after
home=pathlib.Path(json.loads((E/'state.json').read_text())['home'])
with sqlite3.connect(f'file:{home}/atc.db?mode=ro',uri=True) as db:
 checks['source_sessions_zero']=db.execute('select count(*) from sessions').fetchone()[0]==0
staged=pathlib.Path(next(p for p in before if p.endswith('/source.db'))).parent
with sqlite3.connect(f'file:{staged}/atc.db?mode=ro',uri=True) as db:
 projects=db.execute('select id,repo_path from projects order by id').fetchall()
 checks['mapping_and_detach']=projects[0][0]=='p' and bool(projects[0][1]) and projects[1]==('q',None)
report={'status':'IPC_ACCEPTED_ACTUAL_BUTTON_NOT_ACCEPTED','checks':checks,'passed':sum(checks.values()),'total':len(checks),'inventory':result,'preservation_after':after,'projects':projects,'evidence_origin':'Recovered interrupted actual WKWebView registered IPC; no mocked commands. Fresh filesystem/DB assertions. Not a fresh archive wizard rerun.','unexecuted':['Actual Open/Close/Reopen buttons (Open remains accepted=false; source currently has no Close control)','Normal Quit complete process cleanup','Independent full exact-head review','Postmerge acceptance'],'instrumentation':'AX and screenshot only; console/network not comprehensively instrumented'}
(E/'sol-verification.json').write_text(json.dumps(report,indent=2))
print(json.dumps({'checks':checks,'passed':report['passed'],'total':report['total']},indent=2))
assert all(checks.values())
