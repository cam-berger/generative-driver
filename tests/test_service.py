import tempfile
import time
import unittest
import threading
import socketserver
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sys
from pathlib import Path
import generative_driver


class ServiceTests(unittest.TestCase):
    def test_probe_json_cannot_read_outside_the_assigned_workspace(self):
        """A scripted stage reaches the real gateway without inference or device access."""
        from generative_driver.client import call
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()
            source = home / 'source.bin'; source.write_bytes(b'scripted input')
            outside = home / 'outside-probe.json'; outside.write_text('{}', encoding='utf-8')
            script = home / 'agent.py'
            script.write_text('''import json,sys,pathlib,hashlib,shutil,time
sys.path.insert(0,PACKAGE_PARENT)
from generative_driver.client import call
from generative_driver.toolkit import resources_root
prompt=sys.stdin.read()
if not prompt.startswith('Execute exactly'):
    shutil.copy2(resources_root()/'smoke/model.json','model.json')
    sys.exit(0)
task=json.loads(prompt.split('\\n',1)[1])
if task['stage']=='probe':
    time.sleep(30)
    sys.exit(0)
args=json.loads(next(a.split('=',1)[1] for a in sys.argv if a.startswith('mcp_servers.stage.args=')))
identity={'run_id':args[args.index('--run')+1],'assignment_id':args[args.index('--assignment')+1]}
image=pathlib.Path(task['inputs'][0])
out=call('tool',{**identity,'name':'acquire_firmware_artifact','arguments':{'source_path':str(image),'expected_sha256':hashlib.sha256(image.read_bytes()).hexdigest(),'origin':'provided_binary'}},args[args.index('--home')+1])
report={'status':'completed','summary':'Scripted import','artifacts':[{'path':out[k],'sha256':hashlib.sha256(pathlib.Path(out[k]).read_bytes()).hexdigest(),'kind':'evidence'} for k in ('artifact','provenance')],'checks':[{'name':'import','status':'pass','evidence':[out['provenance']]}],'unresolved':[]}
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps(report)}}))
'''.replace('PACKAGE_PARENT', repr(str(Path(generative_driver.__file__).resolve().parents[1]))), encoding='utf-8')
            run = None
            try:
                run = call('start', {'goal':'Scripted evidence path boundary', 'inputs':{'image.bin':str(source)},
                    'executor_config':{'command':[sys.executable,str(script)]}}, home)
                # The wait ends as soon as probe starts: its length only bounds a run that never gets there.
                until = time.monotonic() + 60
                assignment = None
                while time.monotonic() < until:
                    assignments = [event['data'] for event in call('events', run, home)['events']
                                   if event['kind'] == 'stage.assigned' and event['data']['stage'] == 'probe']
                    state = call('status', run, home)
                    if assignments and (state['status'], state['stage']) == ('running', 'probe'):
                        assignment = assignments[-1]
                        break
                    time.sleep(.02)
                self.assertIsNotNone(assignment, call('result', run, home))
                model = next(path for path in assignment['inputs'] if (Path(path) / 'model.json').is_file())
                identity = {**run, 'assignment_id':assignment['id']}
                tools = call('tools', identity, home)['tools']
                contract = next(tool for tool in tools if tool['name'] == 'probe_diff')
                self.assertIn('probe_json', contract['inputSchema']['required'])
                # A relative path is read against the stage workspace; this one leaves it.
                for evidence in (str(outside), '../outside-probe.json'):
                    refused = call('tool', {**identity, 'name':'probe_diff',
                        'arguments':{'model_dir':model, 'probe_json':evidence}}, home)
                    self.assertFalse(refused.get('ok'), refused)
                    self.assertIn('outside this stage workspace: probe_json', refused.get('reason', ''), refused)
                dispatched = [event for event in call('events', run, home)['events']
                              if event['kind'] == 'tool.started' and event['data']['name'] == 'probe_diff']
                self.assertEqual(dispatched, [])
            finally:
                if run is not None:
                    call('cancel', run, home)
                call('shutdown', {}, home)

    def test_uncertain_effect_refuses_another_write_but_allows_read_only_observation(self):
        """A localhost scripted device exercises real managed TCP dispatch, no hardware."""
        from generative_driver.client import call
        received=[]
        class Device(socketserver.StreamRequestHandler):
            def handle(self):
                while True:
                    command=self.rfile.readline()
                    if not command:return
                    received.append(command)
                    if command==b'ID?\n': self.wfile.write(b'DEMO-42\n');self.wfile.flush()
                    else:return  # A write may have happened, but its reply was lost.
        server=socketserver.ThreadingTCPServer(('127.0.0.1',0),Device)
        server.daemon_threads=True
        threading.Thread(target=server.serve_forever,daemon=True).start()
        with tempfile.TemporaryDirectory() as home:
            source=Path(home)/'owned.bin';source.write_bytes(b'contract fixture')
            fake=Path(home)/'uncertain_agent.py'
            fake.write_text('''import json,sys,pathlib,hashlib
sys.path.insert(0,PACKAGE_PARENT)
from generative_driver.client import call
from generative_driver.toolkit import resources_root
prompt=sys.stdin.read()
if not prompt.startswith('Execute exactly'):
 model=json.loads((resources_root()/'smoke/model.json').read_text())
 model['channel']={'type':'tcp'};model['operations']['measure']['effect']='write'
 pathlib.Path('model.json').write_text(json.dumps(model))
 sys.exit(0)
task=json.loads(prompt.split('\\n',1)[1])
args=json.loads(next(a.split('=',1)[1] for a in sys.argv if a.startswith('mcp_servers.stage.args=')))
home=args[args.index('--home')+1]
identity={'run_id':args[args.index('--run')+1],'assignment_id':args[args.index('--assignment')+1]}
def invoke(name,arguments):return call('tool',{**identity,'name':name,'arguments':arguments},home)
if task['stage']=='acquire':
 image=pathlib.Path(task['inputs'][0])
 out=invoke('acquire_firmware_artifact',{'source_path':str(image),'expected_sha256':hashlib.sha256(image.read_bytes()).hexdigest(),'origin':'provided_binary'})
 r={'status':'completed','summary':'Scripted import','artifacts':[{'path':out[k],'sha256':hashlib.sha256(pathlib.Path(out[k]).read_bytes()).hexdigest(),'kind':'evidence'} for k in ('artifact','provenance')],'checks':[{'name':'import','status':'pass','evidence':[out['provenance']]}],'unresolved':[]}
else:
 model=next(str(p.parent) for p in pathlib.Path('.').rglob('model.json'))
 first=invoke('interface_execute',{'model_dir':str(pathlib.Path(model).resolve()),'operation':'measure'})
 second=invoke('interface_execute',{'model_dir':str(pathlib.Path(model).resolve()),'operation':'measure'})
 observation=invoke('interface_execute',{'model_dir':str(pathlib.Path(model).resolve()),'operation':'identify'})
 print(json.dumps({'type':'fixture.results','first':first,'second':second,'observation':observation}))
 r={'status':'blocked','summary':'Uncertain scripted device response','artifacts':[],'checks':[],'unresolved':['operator must reconcile']}
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps(r)}}))
'''.replace('PACKAGE_PARENT',repr(str(Path(generative_driver.__file__).resolve().parents[1]))))
            try:
                run=call('start',{'goal':'Managed uncertainty contract','inputs':{'image.bin':str(source)},
                    'binding':{'host':'127.0.0.1','port':server.server_address[1]},'effects':['write'],
                    'executor_config':{'command':[sys.executable,str(fake)]}},home)
                # The wait ends as soon as the run stops: its length only bounds a run that never does.
                until=time.monotonic()+60
                while time.monotonic()<until:
                    result=call('result',run,home)
                    if result['status'] in ('failed','blocked'):break
                    time.sleep(.03)
                self.assertEqual(result['stage'],'probe',result)
                self.assertTrue(result['uncertain_effect'],result)
                # The worker's blocked report is only notes; the uncertain write is the safety stop.
                self.assertEqual((result['status'],result['outcome_category']),('blocked','safety'),result)
                self.assertIn('reconciliation',result['reason'])
                self.assertNotIn('ground',[r['stage'] for r in result['worker_reports']])
                rows=[json.loads(line) for record in result['worker_reports'] for line in Path(record['transcript']).read_text().splitlines()]
                fixture=next(row for row in rows if row.get('type')=='fixture.results')
                self.assertFalse(fixture['first']['ok'])
                self.assertIn('uncertain',fixture['second']['reason'])
                self.assertTrue(fixture['observation']['ok'],fixture)
                self.assertEqual(received.count(b'T\n'),1,received)
            finally:
                call('shutdown',{},home)
                server.shutdown();server.server_close()

    def test_observed_acquisition_is_accepted_but_altered_evidence_cannot_resume(self):
        from generative_driver.client import call
        with tempfile.TemporaryDirectory() as home:
            source = Path(home)/'source.bin'
            source.write_bytes(b'owned scripted contract image')
            fake = Path(home)/'agent.py'
            fake.write_text('''import json,sys,pathlib,hashlib,time
sys.path.insert(0,SOURCE_ROOT)
from generative_driver.client import call
prompt=sys.stdin.read()
print(json.dumps({'type':'fixture.prompt','prompt':prompt}))
task=json.loads(prompt.split('\\n',1)[1]) if prompt.startswith('Execute exactly') else {'stage':'interpret'}
if task['stage']=='probe': time.sleep(30)
r={'status':'blocked','summary':'Scripted interpretation stop','artifacts':[],'checks':[],'unresolved':['no actual model inference']}
if task['stage']=='acquire':
    encoded=next(a.split('=',1)[1] for a in sys.argv if a.startswith('mcp_servers.stage.args='))
    args=json.loads(encoded)
    home=args[args.index('--home')+1]; run=args[args.index('--run')+1]; assignment=args[args.index('--assignment')+1]
    image=pathlib.Path(task['inputs'][0]); sha=hashlib.sha256(image.read_bytes()).hexdigest()
    out=call('tool',{'run_id':run,'assignment_id':assignment,'name':'acquire_firmware_artifact','arguments':{'source_path':str(image),'expected_sha256':sha,'origin':'provided_binary'}},home)
    assert out.get('available'),out
    r={'status':'completed','summary':'Imported the supplied bytes','artifacts':[{'path':out[k],'sha256':hashlib.sha256(pathlib.Path(out[k]).read_bytes()).hexdigest(),'kind':'evidence'} for k in ('artifact','provenance')],'checks':[{'name':'import','status':'pass','evidence':[out['provenance']]}],'unresolved':[]}
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps(r)}}))
'''.replace('SOURCE_ROOT',repr(str(Path(generative_driver.__file__).resolve().parents[1]))))
            try:
                goal='Import a scripted firmware fixture: PRIVATE-OPERATOR-GOAL'
                # No repairs, so that the one interpretation that leaves no model is not sent back (run-faults 06).
                run=call('start',{'goal':goal,'inputs':{'image.bin':str(source)},'max_revisions':0,
                    'executor_config':{'command':[sys.executable,str(fake)]}},home)
                # The wait ends as soon as probe starts: its length only bounds a run that never gets there.
                until=time.monotonic()+60
                while time.monotonic()<until:
                    result=call('result',run,home)
                    if (result['status'],result['stage'])==('running','probe') or result['status'] in ('failed','blocked','completed'):break
                    time.sleep(.03)
                details = [Path(r['stderr']).read_text() for r in result['worker_reports'] if Path(r['stderr']).exists()]
                self.assertEqual((result['status'],result['stage']),('running','probe'),details or result)
                # Interpretation produced no model: its notes record the failed collection and the run continues.
                self.assertEqual([h['stage'] for h in result['accepted_handoffs']],['acquire','interpret'])
                interpret=result['accepted_handoffs'][1]
                self.assertEqual(interpret['artifacts'],[])
                notes=interpret['notes']['inline']
                self.assertFalse(next(c for c in notes['configurator']['checks'] if c['name']=='sealed_model_collection')['passed'])
                self.assertEqual(notes['outcome']['kind'],'advance')
                last=next(r for r in result['worker_reports'] if r['stage']=='interpret')
                prompt=next(json.loads(line)['prompt'] for line in Path(last['transcript']).read_text().splitlines() if json.loads(line).get('type')=='fixture.prompt')
                self.assertNotIn('PRIVATE-OPERATOR-GOAL',prompt)
                self.assertNotIn('provenance.json',prompt)
                call('cancel',run,home)
                until=time.monotonic()+10
                while call('status',run,home)['stopping'] and time.monotonic()<until:time.sleep(.03)
                artifact=Path(result['accepted_handoffs'][0]['artifacts'][0]['path'])
                artifact.write_bytes(b'changed after acceptance')
                resumed=call('resume',run,home)
                self.assertFalse(resumed['ok'])
                self.assertIn('Stale handoff',resumed['reason'])
            finally:
                call('shutdown',{},home)

    def test_cancellation_remains_responsive_during_a_slow_external_tool(self):
        from generative_driver.client import call
        entered, release = threading.Event(), threading.Event()
        class Source(BaseHTTPRequestHandler):
            def do_GET(self):
                entered.set()
                release.wait(10)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'scripted download contract')
            def log_message(self,*args):
                pass
        server = ThreadingHTTPServer(('127.0.0.1',0),Source)
        server_thread = threading.Thread(target=server.serve_forever,daemon=True)
        server_thread.start()
        with tempfile.TemporaryDirectory() as home:
            worker = None
            try:
                run = call('start', {'goal':'Scripted slow download contract',
                    'executor_config':{'command':[sys.executable,'-c','import time; time.sleep(20)']}},home=home)
                until = time.monotonic()+5
                assignments = []
                state = {}
                while time.monotonic()<until:
                    events = call('events',run,home=home)['events']
                    assignments = [e['data'] for e in events if e['kind']=='stage.assigned']
                    state = call('status',run,home=home)
                    if assignments and (state['status'],state['stage']) == ('running','acquire'): break
                    time.sleep(.02)
                self.assertTrue(assignments, call('result',run,home=home))
                self.assertEqual((state.get('status'),state.get('stage')),('running','acquire'),state)
                worker = threading.Thread(target=call,args=('tool',{**run,'assignment_id':assignments[0]['id'],
                    'name':'acquire_datasheet','arguments':{'url':f'http://127.0.0.1:{server.server_port}/data','expected_sha256':'0'*64}},home),daemon=True)
                worker.start()
                self.assertTrue(entered.wait(5),'Tool did not reach the external scripted source')
                started = time.monotonic()
                cancelled = call('cancel',run,home=home)
                self.assertEqual(cancelled['status'],'cancelled')
                self.assertTrue(cancelled['stopping'], cancelled)
                self.assertLess(time.monotonic()-started,2)
                reconciliation=call('respond',{**run,'observation':{'source':'scripted test',
                    'message':'The tool has stopped','prior_execution_stopped':True,
                    'effect_resolution':'confirmed_safe'}},home)
                self.assertFalse(reconciliation['ok'])
                self.assertIn('stopping',reconciliation['reason'])
            finally:
                release.set()
                if worker: worker.join(10)
                call('shutdown',{},home=home)
                server.shutdown()
                server.server_close()

    def test_background_run_is_visible_after_the_start_client_disconnects(self):
        from generative_driver.client import call
        with tempfile.TemporaryDirectory() as home:
            try:
                started = call('start', {'goal':'Classify an unavailable input', 'executor':'codex',
                    'executor_config':{'command':['no-such-runtime']}}, home=home)
                until = time.monotonic() + 5
                while time.monotonic() < until:
                    status = call('status', {'run_id':started['run_id']}, home=home)
                    if status['status'] == 'blocked':
                        break
                    time.sleep(.03)
                self.assertEqual(status['status'], 'blocked')
                self.assertEqual(call('result', {'run_id':started['run_id']}, home=home)['run_id'], started['run_id'])
            finally:
                call('shutdown', {}, home=home)


if __name__ == '__main__':
    unittest.main()
