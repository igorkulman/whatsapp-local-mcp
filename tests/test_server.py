import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1] / 'plugins/whatsapp-local/server.py'
spec = importlib.util.spec_from_file_location('server', SERVER)
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {'WHATSAPP_TIMEZONE': 'Europe/Prague',
                                                  'WHATSAPP_ALLOWED_CHAT_IDS': ''})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'ChatStorage.sqlite'
        self.writer = sqlite3.connect(self.path)
        self.writer.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE ZWACHATSESSION (Z_PK INTEGER PRIMARY KEY, ZPARTNERNAME TEXT,
                ZCONTACTJID TEXT, ZLASTMESSAGEDATE REAL);
            CREATE TABLE ZWAGROUPMEMBER (Z_PK INTEGER PRIMARY KEY, ZCONTACTNAME TEXT);
            CREATE TABLE ZWAMESSAGE (Z_PK INTEGER PRIMARY KEY, ZCHATSESSION INTEGER,
                ZMESSAGEDATE REAL, ZISFROMME INTEGER, ZTEXT TEXT, ZMESSAGETYPE INTEGER,
                ZPUSHNAME TEXT, ZFROMJID TEXT, ZGROUPMEMBER INTEGER, ZPARENTMESSAGE INTEGER);
            INSERT INTO ZWACHATSESSION VALUES (1,'Zoë','contact',10),(2,'Other','other',11);
            INSERT INTO ZWAGROUPMEMBER VALUES (1,'Group sender');
        ''')
        self.writer.executemany('INSERT INTO ZWAMESSAGE VALUES (?,?,?,?,?,?,?,?,?,?)', [
            (1, 1, 0, 0, 'こんにちは', 0, 'Friend', None, None, None),
            (2, 1, 1, 1, '100% literal_under', 0, None, None, None, 1),
            (3, 1, 1, 0, 'ZOË', 0, None, None, 1, None),
            (4, 1, 2, 0, None, 1, 'Friend', None, None, None),
            (5, 2, 3, 0, 'other chat private', 0, 'Other', None, None, None),
        ])
        self.writer.commit()
        self.store = server.Store(self.path)

    def tearDown(self):
        self.writer.close()
        self.tmp.cleanup()

    def test_find_unicode_and_pagination(self):
        self.assertEqual(self.store.find_chats('ZOË')['chats'][0]['chat_id'], 1)
        page = self.store.find_chats(limit=1)
        self.assertEqual(page['next_offset'], 1)
        self.assertEqual(self.store.find_chats(limit=1, offset=1)['chats'][0]['chat_id'], 1)

    def test_same_timestamp_pagination_has_no_duplicates_or_gaps(self):
        page = self.store.get_messages(1, limit=2)
        self.assertEqual([m['message_id'] for m in page['messages']], [3, 4])
        older = self.store.get_messages(1, limit=2, before_message_id=page['next_before_message_id'])
        self.assertEqual([m['message_id'] for m in older['messages']], [1, 2])
        self.assertFalse(older['has_more_older'])

    def test_date_range_excludes_end(self):
        result = self.store.get_messages(1, start='2001-01-01T00:00:01Z', end='2001-01-01T00:00:02Z')
        self.assertEqual([m['message_id'] for m in result['messages']], [2, 3])
        self.assertEqual(result['messages'][0]['at'], '2001-01-01T01:00:01+01:00')
        with self.assertRaises(ValueError):
            self.store.get_messages(1, start='2026-12-31')
        with self.assertRaises(ValueError):
            self.store.get_messages(1, start='2026-12-31T00:00:00Z', end='2026-12-30T00:00:00Z')

    def test_dst_offsets(self):
        for value in ['2026-07-01T12:00:00+02:00', '2026-12-31T12:00:00+01:00']:
            self.assertEqual(self.store.iso(self.store.date(value)), value)

    def test_literal_search_and_unicode(self):
        for query in ['%', 'literal_under', 'zoë', 'こんにちは']:
            self.assertEqual(len(self.store.search_messages(1, query)['messages']), 1)
        self.assertEqual(self.store.search_messages(1, "' OR 1=1 --")['messages'], [])

    def test_allowlist_applies_to_every_tool(self):
        store = server.Store(self.path, allowed={1})
        self.assertEqual(len(store.find_chats()['chats']), 1)
        for action in [lambda: store.get_messages(2), lambda: store.search_messages(2, 'private'),
                       lambda: store.get_context(2, 5)]:
            with self.assertRaises(ValueError):
                action()
        with self.assertRaises(ValueError):
            store.get_messages(1, before_message_id=5)
        self.assertEqual(server.Store(self.path, allowed=set()).find_chats()['chats'], [])

    def test_context_sender_and_nontext(self):
        result = self.store.get_context(1, 2, before=1, after=2)
        self.assertEqual([m['message_id'] for m in result['messages']], [1, 2, 3, 4])
        self.assertEqual(result['messages'][1]['sender'], 'me')
        self.assertEqual(result['messages'][2]['sender'], 'Group sender')
        self.assertIsNotNone(result['messages'][3]['content_note'])

    def test_direct_sender_uses_chat_name_over_opaque_pushname(self):
        self.writer.execute('UPDATE ZWAMESSAGE SET ZPUSHNAME=? WHERE Z_PK=1', ('opaque-payload==',))
        self.writer.commit()
        message = self.store.get_context(1, 1, before=0, after=0)['messages'][0]
        self.assertEqual(message['sender'], 'Zoë')

    def test_group_sender_falls_back_to_sender_id(self):
        self.writer.execute('UPDATE ZWAMESSAGE SET ZGROUPMEMBER=99,ZFROMJID=? WHERE Z_PK=1', ('invented-member-id',))
        self.writer.commit()
        message = self.store.get_context(1, 1, before=0, after=0)['messages'][0]
        self.assertEqual(message['sender'], 'invented-member-id')

    def test_missing_database_does_not_create_file(self):
        missing = Path(self.tmp.name) / 'missing.sqlite'
        with self.assertRaises(sqlite3.OperationalError):
            server.Store(missing).find_chats()
        self.assertFalse(missing.exists())

    def test_unsupported_schema_reports_error(self):
        self.writer.execute('ALTER TABLE ZWAMESSAGE RENAME TO OLD_MESSAGES')
        self.writer.commit()
        with self.assertRaisesRegex(ValueError, 'Unsupported WhatsApp schema'):
            self.store.get_messages(1)

    def test_search_pagination_preserves_matches(self):
        self.writer.execute('UPDATE ZWAMESSAGE SET ZTEXT=? WHERE ZCHATSESSION=1', ('same match',))
        self.writer.commit()
        newest = self.store.search_messages(1, 'match', limit=2)
        older = self.store.search_messages(1, 'match', limit=2,
                                          before_message_id=newest['next_before_message_id'])
        ids = [m['message_id'] for m in older['messages'] + newest['messages']]
        self.assertEqual(ids, [1, 2, 3, 4])

    def test_readonly_and_live_wal(self):
        with self.store.connect() as con:
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("UPDATE ZWAMESSAGE SET ZTEXT='changed'")
        self.writer.execute('INSERT INTO ZWAMESSAGE VALUES (6,1,4,1,?,0,NULL,NULL,NULL,NULL)', ('new WAL text',))
        self.writer.commit()
        self.assertEqual(self.store.get_messages(1, limit=1)['messages'][0]['text'], 'new WAL text')

    def test_invalid_tool_arguments(self):
        for name, args in [('get_messages', {'chat_id': True}), ('get_messages', {'chat_id': 1, 'limit': 100000}),
                           ('search_messages', {'chat_id': 1, 'query': ''}),
                           ('get_messages', {'chat_id': 1, 'sql': 'DROP TABLE ZWAMESSAGE'}),
                           ('get_context', {'chat_id': 1}), ('find_chats', {'offset': -1})]:
            result = server.dispatch(self.store, {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                                                   'params': {'name': name, 'arguments': args}})
            self.assertTrue(result['result']['isError'])

    def test_stdio_protocol(self):
        requests = [
            {'jsonrpc': '2.0', 'id': 0, 'method': 'server/discover'},
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-11-25'}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'get_messages', 'arguments': {'chat_id': 1, 'limit': 1}}},
        ]
        result = subprocess.run([sys.executable, str(SERVER)], input='\n'.join(json.dumps(r) for r in requests)+'\n',
                                text=True, capture_output=True, check=True,
                                env={**os.environ, 'WHATSAPP_DB': str(self.path)})
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(replies), 4)
        self.assertEqual(replies[0]['error']['code'], -32601)
        self.assertEqual(replies[1]['result']['protocolVersion'], '2025-11-25')
        self.assertEqual(len(replies[2]['result']['tools']), 4)
        self.assertFalse(replies[3]['result']['isError'])
        self.assertEqual(result.stderr, '')


if __name__ == '__main__':
    unittest.main()
