from datetime import date
from pathlib import Path
import json
import socket
import tempfile
import threading
import unittest

from owner_assistant import ask_local, compound, validate


class OwnerAssistantPlanningTests(unittest.TestCase):
    today = date(2026,12,8)
    inventory = {'reports': {'ledger-trial':{},'roll-slips':{}},
                 'guides': {'school-migration':{},'fee-plans':{}},
                 'datasets': {'fee-received':{},'student-attendance':{}}}

    def test_plan_open_query_can_pick_guide_and_actual_dataset(self):
        raw={'actions':[
            {'kind':'dataset','key':'fee-received','relative':'month_to_date','breakdown':'students'},
            {'kind':'report','key':'ledger-trial'},
            {'kind':'guide','key':'school-migration'},
        ]}
        result=validate(raw,self.inventory,today=self.today,previous=None)
        self.assertEqual([a.key for a in result],['fee-received','ledger-trial','school-migration'])
        self.assertEqual(result[0].period,(date(2026,12,1),self.today))

    def test_validate_rejects_invented_queries_cross_scope_and_urls(self):
        good={'kind':'dataset','key':'student-attendance','relative':'today','breakdown':'people','status':'Absent'}
        for update in ({'kind':'write'}, {'key':'unknown'}, {'key':'/workspace/vendor'}, {'sql':'SELECT 1'},
                       {'scope':'all'}, {'campus':'foreign'}, {'url':'https://example.invalid/'},
                       {'breakdown':'schools'}, {'status':'made-up'}, {'key':{}},
                       {'date_from':'2026-12-09','date_to':'2026-12-09'}):
            self.assertEqual(validate({'actions':[good,{**good,**update}]},self.inventory,
                                      today=self.today,previous=None),[],update)
        self.assertEqual(validate({'actions':[good]*4},self.inventory,today=self.today,previous=None),[])

    def test_local_inference_socket_and_no_http_fallback(self):
        self.assertIsNone(ask_local('https://example.invalid',{'question':'Anything?'}))
        try:
            bound=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        except PermissionError:
            self.skipTest('Unix sockets disabled in this executor; mocked transport tested separately')
        with tempfile.TemporaryDirectory() as tmp, bound as server:
            address=str(Path(tmp)/'ai.sock')
            server.bind(address);server.listen(1)
            observed=[]
            def fake_inference():
                client,_=server.accept()
                with client, client.makefile('rb') as reader:
                    observed.append(json.loads(reader.readline()))
                    client.sendall(b'{"actions":[{"kind":"report","key":"roll-slips"}]}\n')
            thread=threading.Thread(target=fake_inference,daemon=True);thread.start()
            answer=ask_local(address,{'question':'Give me the numbers for entry to exams'})
            thread.join(2)
            self.assertEqual(observed,[{'question':'Give me the numbers for entry to exams'}])
            self.assertEqual(answer['actions'][0]['key'],'roll-slips')

    def test_mock_transport_uses_only_unix_socket_and_bounded_response(self):
        from io import BytesIO
        from types import SimpleNamespace
        from unittest.mock import MagicMock,patch
        sock=MagicMock()
        peer=sock.__enter__.return_value
        peer.makefile.return_value=BytesIO(b'{"actions":[{"kind":"report","key":"roll-slips"}]}\n')
        fake_stat=SimpleNamespace(st_mode=0o140600)
        with patch('owner_assistant.Path.stat',return_value=fake_stat), patch(
            'owner_assistant.socket.socket',return_value=sock
        ) as create:
            result=ask_local('/tmp/owner-test.sock',{'question':'Novel phrasing'})
        create.assert_called_once_with(socket.AF_UNIX,socket.SOCK_STREAM)
        peer.connect.assert_called_once_with('/tmp/owner-test.sock')
        self.assertEqual(result['actions'][0]['key'],'roll-slips')
        self.assertIn(b'Novel phrasing',peer.sendall.call_args.args[0])

    def test_built_in_mixes_modules_without_inference_and_never_omits(self):
        combined=compound('Student attendance today; fee collected yesterday; trial balance',
                          today=self.today,selected_month=self.today.replace(day=1))
        self.assertEqual([(a.kind,a.key) for a in combined],
                         [('dataset','student-attendance'),('dataset','fee-received'),('report','ledger-trial')])
        self.assertEqual(compound('Student attendance today; unsupported request zzzz',
                                  today=self.today,selected_month=None),[])
