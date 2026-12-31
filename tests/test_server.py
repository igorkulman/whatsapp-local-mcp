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


def pv(value):
    encoded = bytearray()
    while value >= 128:
        encoded.append((value & 127) | 128)
        value >>= 7
    return bytes(encoded) + bytes([value])


def pb(number, value):
    if isinstance(value, str):
        value = value.encode('utf-8')
    return pv(number * 8 + 2) + pv(len(value)) + value


def pi(number, value):
    return pv(number * 8) + pv(value)


def reaction(emoji, sender='friend@lid', timestamp=1609459200000, kind=1):
    entry = pb(1, 'invented-reaction-id')
    if kind == 1:
        if sender is not None:
            entry += pb(2, sender)
        entry += pb(3, emoji)
        if timestamp is not None:
            entry += pi(4, timestamp)
    else:
        entry += pb(2, emoji)
        if timestamp is not None:
            entry += pi(3, timestamp)
    return pb(kind, entry)


class ReceiptTests(unittest.TestCase):
    def test_multi_byte_lengths_preserve_every_reactor(self):
        blob = pb(7, b''.join(reaction('❤️', sender='person%d@lid' % n) for n in range(20)))
        self.assertGreater(len(blob), 128)
        items, status = server.decode_reactions(blob)
        self.assertEqual(status, 'decoded')
        self.assertEqual(len(items), 20)
        self.assertTrue(all(item['emoji'] == '❤️' for item in items))

    def test_emoji_sequences_are_preserved(self):
        for emoji in ['❤️', '👍🏽', '👩\u200d💻', '🇯🇵', '1️⃣']:
            items, status = server.decode_reactions(pb(7, reaction(emoji)))
            self.assertEqual(status, 'decoded')
            self.assertEqual(items[0]['emoji'], emoji)

    def test_unknown_nonreaction_fields_are_not_scanned_for_emoji(self):
        self.assertEqual(server.decode_reactions(pb(2, '❤️') + pi(3, 123) +
                                               pv(9 * 8 + 1) + bytes(8) +
                                               pv(10 * 8 + 5) + bytes(4)), ([], 'decoded'))

    def test_changes_removals_and_duplicate_current_entries(self):
        blob = pb(7, reaction('❤️', timestamp=30) + reaction('👍', timestamp=10) +
                  reaction('❤️', timestamp=30))
        items, status = server.decode_reactions(blob)
        self.assertEqual(status, 'decoded')
        self.assertEqual([item['emoji'] for item in items], ['❤️'])
        self.assertEqual(server.decode_reactions(blob + pb(7, reaction('', timestamp=40))), ([], 'decoded'))

    def test_unattributed_layout_is_not_assigned_to_me(self):
        items, status = server.decode_reactions(pb(7, reaction('👍', kind=2)))
        self.assertEqual(status, 'decoded')
        self.assertEqual(items[0]['emoji'], '👍')
        self.assertIsNone(items[0]['sender_id'])

    def test_removed_emoji_may_be_omitted_as_a_protobuf_default(self):
        tombstone = pb(1, pb(1, 'invented-id') + pb(2, 'friend@lid') + pi(4, 40))
        blob = pb(7, reaction('❤️', timestamp=30) + tombstone)
        self.assertEqual(server.decode_reactions(blob), ([], 'decoded'))

    def test_absence_unknown_and_corruption_have_distinct_statuses(self):
        self.assertEqual(server.decode_reactions(None), ([], 'unavailable'))
        self.assertEqual(server.decode_reactions(b''), ([], 'decoded'))
        self.assertEqual(server.decode_reactions(pb(7, pb(9, b''))), ([], 'partial'))
        for blob in [b'\x00', b'\x3a\xff', b'\x3b', pi(7, 1), pb(7, pb(1, b'')),
                     b'\x08' + b'\xff' * 9 + b'\x02', pb(7, reaction('x' * 129)),
                     pb(7, reaction(b'\xff')), pb(7, reaction('❤️', sender=b'\x81\xff'))]:
            with self.subTest(blob_length=len(blob)):
                self.assertEqual(server.decode_reactions(blob), ([], 'unsupported'))

    def test_unexpected_entry_marks_known_results_partial(self):
        items, status = server.decode_reactions(pb(7, reaction('👍') + pb(9, b'')))
        self.assertEqual(status, 'partial')
        self.assertEqual(items[0]['emoji'], '👍')

    def test_limits_are_reported_instead_of_silent_truncation(self):
        blob = pb(7, b''.join(reaction('👍', sender='person%d@lid' % n) for n in range(257)))
        items, status = server.decode_reactions(blob)
        self.assertEqual((len(items), status), (256, 'partial'))
        self.assertEqual(server.decode_reactions(bytes(262145)), ([], 'unsupported'))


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
            INSERT INTO ZWACHATSESSION VALUES (1,'Zoë','friend@lid',10),(2,'Other','other@lid',11);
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

    def receipt(self, message_id, blob):
        columns = {r[1] for r in self.writer.execute('PRAGMA table_info(ZWAMESSAGE)')}
        if 'ZMESSAGEINFO' not in columns:
            self.writer.execute('ALTER TABLE ZWAMESSAGE ADD COLUMN ZMESSAGEINFO INTEGER')
        self.writer.execute('CREATE TABLE IF NOT EXISTS ZWAMESSAGEINFO '
                            '(Z_PK INTEGER PRIMARY KEY,ZRECEIPTINFO BLOB)')
        self.writer.execute('INSERT OR REPLACE INTO ZWAMESSAGEINFO VALUES (?,?)', (message_id+100, blob))
        self.writer.execute('UPDATE ZWAMESSAGE SET ZMESSAGEINFO=? WHERE Z_PK=?', (message_id+100, message_id))
        self.writer.commit()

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

    def test_reactions_are_in_all_message_tools(self):
        self.receipt(2, pb(7, reaction('❤️')))
        for page in [self.store.get_messages(1), self.store.search_messages(1, '100%'),
                     self.store.get_context(1, 2, before=0, after=0)]:
            message = next(m for m in page['messages'] if m['message_id'] == 2)
            self.assertEqual(message['reactions_status'], 'decoded')
            self.assertEqual(message['reactions'], [{'emoji': '❤️', 'sender_id': 'friend@lid',
                                                     'sender': 'Zoë', 'from_me': False,
                                                     'at': '2021-01-01T01:00:00+01:00'}])

    def test_missing_metadata_and_bad_blobs_do_not_hide_messages(self):
        self.assertEqual(self.store.get_messages(1)['messages'][0]['reactions_status'], 'unavailable')
        self.receipt(2, b'\xff')
        message = self.store.get_context(1, 2, before=0, after=0)['messages'][0]
        self.assertEqual(message['text'], '100% literal_under')
        self.assertEqual((message['reactions'], message['reactions_status']), ([], 'unsupported'))

    def test_valid_metadata_without_reactions_is_decoded_empty(self):
        self.receipt(2, pi(3, 1609459200))
        message = self.store.get_context(1, 2, before=0, after=0)['messages'][0]
        self.assertEqual((message['reactions'], message['reactions_status']), ([], 'decoded'))

    def test_reaction_actor_is_not_guessed_from_parent_direction(self):
        self.receipt(2, pb(7, reaction('👍', kind=2)))
        item = self.store.get_context(1, 2, before=0, after=0)['messages'][0]['reactions'][0]
        self.assertIsNone(item['sender'])
        self.assertIsNone(item['from_me'])
        self.receipt(2, pb(7, reaction('👍', sender='unresolved@s.whatsapp.net')))
        item = self.store.get_context(1, 2, before=0, after=0)['messages'][0]['reactions'][0]
        self.assertEqual(item['sender'], 'unresolved@s.whatsapp.net')
        self.assertIsNone(item['from_me'])

    def test_explicit_own_jid_and_device_suffix_are_resolved(self):
        self.writer.execute('UPDATE ZWAMESSAGE SET ZFROMJID=? WHERE Z_PK=2', ('owner@lid',))
        self.writer.commit()
        self.receipt(1, pb(7, reaction('👍', sender='owner:2@lid')))
        item = self.store.get_context(1, 1, before=0, after=0)['messages'][0]['reactions'][0]
        self.assertEqual(item['sender'], 'me')
        self.assertTrue(item['from_me'])

    def test_reaction_group_identity_stays_inside_allowed_chat(self):
        self.writer.executescript('''
            ALTER TABLE ZWAGROUPMEMBER ADD COLUMN ZCHATSESSION INTEGER;
            ALTER TABLE ZWAGROUPMEMBER ADD COLUMN ZMEMBERJID TEXT;
            UPDATE ZWAGROUPMEMBER SET ZCHATSESSION=1,ZMEMBERJID='member@lid' WHERE Z_PK=1;
            INSERT INTO ZWAGROUPMEMBER VALUES (2,'Hidden name',2,'hidden@lid');
        ''')
        self.receipt(2, pb(7, reaction('👍', sender='member@lid') + reaction('❤️', sender='hidden@lid')))
        store = server.Store(self.path, allowed={1})
        items = store.get_context(1, 2, before=0, after=0)['messages'][0]['reactions']
        self.assertEqual(items[0]['sender'], 'Group sender')
        self.assertEqual(items[1]['sender'], 'hidden@lid')
        self.assertIsNone(items[1]['from_me'])

    def test_bad_reaction_time_is_reported_as_partial(self):
        self.receipt(2, pb(7, reaction('👍', timestamp=2**64-1)))
        message = self.store.get_context(1, 2, before=0, after=0)['messages'][0]
        self.assertEqual(message['reactions_status'], 'partial')
        self.assertIsNone(message['reactions'][0]['at'])

    def test_stdio_returns_reactions(self):
        self.receipt(2, pb(7, reaction('❤️')))
        request = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                   'params': {'name': 'get_context', 'arguments': {'chat_id': 1, 'message_id': 2,
                                                                  'before': 0, 'after': 0}}}
        result = subprocess.run([sys.executable, str(SERVER)], input=json.dumps(request)+'\n',
                                text=True, capture_output=True, check=True,
                                env={**os.environ, 'WHATSAPP_DB': str(self.path)})
        response = json.loads(result.stdout)['result']
        self.assertFalse(response['isError'])
        message = json.loads(response['content'][0]['text'])['messages'][0]
        self.assertEqual(message['reactions'][0]['emoji'], '❤️')
        self.assertEqual(message['reactions_status'], 'decoded')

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
