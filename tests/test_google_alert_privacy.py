import contextlib
from email.header import Header
from email.message import EmailMessage
import imaplib
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load_collector():
    bs4 = types.ModuleType('bs4')
    bs4.BeautifulSoup = lambda *_args: types.SimpleNamespace(find_all=lambda *a, **k: [])
    spec = importlib.util.spec_from_file_location('test_google_collector', ROOT / 'collectors/google_alerts.py')
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'bs4': bs4}):
        spec.loader.exec_module(module)
    return module


def load_script(collector):
    spec = importlib.util.spec_from_file_location('test_collect_alerts', ROOT / 'scripts/collect_google_alerts.py')
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'collectors.google_alerts': types.SimpleNamespace(GoogleAlertsCollector=collector)}):
        spec.loader.exec_module(module)
    return module


class FakeMailbox:
    """UID-based in-memory fixture: no real mail or network access."""
    def __init__(self, messages, *, missing_body=(), fail_header=(), fail_body=(), search_ok=True):
        # Each value is (subject-only header bytes, full-message bytes).
        self.messages = messages
        self.missing_body = set(missing_body)
        self.fail_header = set(fail_header)
        self.fail_body = set(fail_body)
        self.search_ok = search_ok
        self.selected = None
        self.calls = []
        self.logged_out = False

    def login(self, *_):
        return 'OK', []

    def select(self, folder, readonly=False):
        self.selected = (folder, readonly)
        return 'OK', []

    def search(self, *_):
        raise AssertionError('Do not use unstable IMAP sequence numbers')

    def fetch(self, *_):
        raise AssertionError('Do not use unstable IMAP sequence numbers')

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == 'SEARCH':
            return ('OK', [b' '.join(self.messages)]) if self.search_ok else ('NO', [])
        self.assert_fetch_command(command, args)
        uid, mode = args
        header, full = self.messages[uid]
        if mode == '(BODY.PEEK[HEADER.FIELDS (SUBJECT)])':
            if uid in self.fail_header:
                return 'NO', []
            return 'OK', [None] if header is None else self.literal(uid, b'HEADER.FIELDS (SUBJECT)', header)
        if mode == '(BODY.PEEK[])':
            if uid in self.fail_body:
                return 'NO', []
            return 'OK', [None] if uid in self.missing_body else self.literal(uid, b'', full)
        raise AssertionError(f'Unexpected IMAP fetch mode: {mode}')

    @staticmethod
    def literal(uid, section, content):
        metadata = b'1 (UID ' + uid + b' BODY[' + section + b'] {' + str(len(content)).encode() + b'}'
        return [(metadata, content), b')']

    @staticmethod
    def assert_fetch_command(command, args):
        if command != 'FETCH' or len(args) != 2:
            raise AssertionError('Unexpected UID command')

    def logout(self):
        self.logged_out = True
        return 'BYE', []


def fixture_message(subject, body):
    # Encoded-word headers exercise the same path as real multilingual mail.
    encoded = Header(subject, 'utf-8').encode().encode('ascii')
    header = b'Subject: ' + encoded + b'\r\n\r\n'
    full = (b'Subject: ' + encoded + b'\r\n'
            b'Content-Type: text/plain; charset=utf-8\r\n\r\n' + body.encode('utf-8'))
    return header, full


class GoogleAlertPrivacyTests(unittest.TestCase):
    def test_collector_uses_uid_and_readonly_peek_without_logging_content(self):
        module = load_collector()
        mail = FakeMailbox({b'4711': fixture_message('Google Alert – private-secret-keyword',
                                                    'https://example.invalid/private-secret-url')})
        output = io.StringIO()
        with patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), contextlib.redirect_stdout(output):
            result = module.GoogleAlertsCollector('user', 'password').fetch()
        self.assertEqual(mail.selected, ('INBOX', True))
        self.assertEqual(mail.calls[0][0], 'SEARCH')
        self.assertEqual([call[1:] for call in mail.calls[1:]], [
            (b'4711', '(BODY.PEEK[HEADER.FIELDS (SUBJECT)])'),
            (b'4711', '(BODY.PEEK[])'),
        ])
        self.assertTrue(mail.logged_out)
        self.assertEqual(len(result['alerts']), 1)
        self.assertIn('private-secret', result['alerts'][0]['link'])
        self.assertNotIn('private-secret', output.getvalue())

    def test_nonmatching_and_missing_headers_never_fetch_body(self):
        module = load_collector()
        messages = {
            b'101': fixture_message('Personal private-secret', 'https://example.invalid/personal'),
            b'102': (b'\r\n', b'Subject: Google Alert\r\n\r\nhttps://example.invalid/unrelated'),
            b'103': fixture_message('Оповещение Google – Склад', 'https://example.invalid/fixture'),
            b'104': fixture_message('Other', 'https://example.invalid/other'),
        }
        mail = FakeMailbox(messages)
        output = io.StringIO()
        with patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), contextlib.redirect_stdout(output):
            result = module.GoogleAlertsCollector('user', 'password').fetch()
        body_uids = [call[1] for call in mail.calls if call[0] == 'FETCH' and call[2] == '(BODY.PEEK[])']
        self.assertEqual(body_uids, [b'103'])
        self.assertEqual([item['link'] for item in result['alerts']], ['https://example.invalid/fixture'])
        self.assertEqual(result['alerts'][0]['keyword'], 'Склад')
        self.assertNotIn('private-secret', output.getvalue())
        self.assertNotIn('Склад', output.getvalue())

    def test_unsolicited_fetch_literal_is_not_used_as_another_uids_header(self):
        module = load_collector()
        messages = {
            b'101': fixture_message('Private', 'https://example.invalid/private'),
            b'102': fixture_message('Google Alert – fixture', 'https://example.invalid/alert'),
        }

        class InterleavedMailbox(FakeMailbox):
            def uid(self, command, *args):
                typ, data = super().uid(command, *args)
                if command == 'FETCH' and args == (b'101', '(BODY.PEEK[HEADER.FIELDS (SUBJECT)])'):
                    data = self.literal(b'102', b'HEADER.FIELDS (SUBJECT)', messages[b'102'][0]) + data
                return typ, data

        mail = InterleavedMailbox(messages)
        with patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), contextlib.redirect_stdout(io.StringIO()):
            result = module.GoogleAlertsCollector('user', 'password').fetch()
        body_uids = [call[1] for call in mail.calls if call[0] == 'FETCH' and call[2] == '(BODY.PEEK[])']
        self.assertEqual(body_uids, [b'102'])
        self.assertEqual([item['link'] for item in result['alerts']], ['https://example.invalid/alert'])

    def test_unverified_literal_and_changed_subject_fail_without_partial_success(self):
        module = load_collector()

        class WrongUidMailbox(FakeMailbox):
            def uid(self, command, *args):
                typ, data = super().uid(command, *args)
                if command == 'FETCH':
                    data = self.literal(b'999', b'HEADER.FIELDS (SUBJECT)', self.messages[b'1'][0])
                return typ, data

        header, _ = fixture_message('Google Alert – first', '')
        _, different_full = fixture_message('Google Alert – second', 'https://example.invalid/other')
        cases = [
            WrongUidMailbox({b'1': (header, different_full)}),
            FakeMailbox({b'1': (header, different_full)}),
        ]
        for mail in cases:
            with self.subTest(mail=mail), patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), \
                 contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):
                    module.GoogleAlertsCollector('user', 'password').fetch()
                self.assertTrue(mail.logged_out)
        self.assertFalse(any(call[0] == 'FETCH' and call[2] == '(BODY.PEEK[])' for call in cases[0].calls))

    def test_fetch_rejects_ambiguous_or_incomplete_responses(self):
        module = load_collector()
        collector = module.GoogleAlertsCollector('unused', 'unused')
        section = rb'\bBODY\[HEADER\.FIELDS\s+\(\s*SUBJECT\s*\)\]'
        literal = b'Subject: Google Alert\r\n\r\n'
        size = str(len(literal)).encode()
        body = b'BODY[HEADER.FIELDS (SUBJECT)] {' + size + b'}'
        valid = [(b'1 (UID 1 ' + body, literal), b')']
        # An unsolicited literal for another UID may precede the real one.
        other = FakeMailbox.literal(b'2', b'HEADER.FIELDS (SUBJECT)', literal)
        self.assertEqual(collector._fetch_bytes(other + valid, b'1', section), literal)
        quoted = [(b'1 (UID 1 X-LABEL "BODY[HEADER.FIELDS (SUBJECT)]" ' + body, literal), b')']
        self.assertEqual(collector._fetch_bytes(quoted, b'1', section), literal)
        invalid = [
            [None], [], [b'1 (UID 1 FLAGS (\\Seen))'],
            [(b'1 (FLAGS (UID 1) ' + body, literal), b')'],
            [(b'1 (X-LABEL "UID 1" ' + body, literal), b')'],
            [(b'1 (UID 1 UID 2 ' + body, literal), b')'],
            [(b'1 (UID 1 BODY[TEXT] {' + size + b'}', literal), b')'],
            [(b'1 (UID 1 BODY[HEADER.FIELDS (SUBJECT)] {99}', literal), b')'],
            [(b'1 (UID 1 ' + body, literal)],
            [(b'1 (' + body, literal), b') 2 (UID 1)'],
            valid + valid,
        ]
        for response in invalid:
            with self.subTest(response=response), self.assertRaises(RuntimeError):
                collector._fetch_bytes(response, b'1', section)

    def test_invalid_search_uids_never_trigger_fetch(self):
        module = load_collector()
        for value in (b'0', b'01', b'4294967296', b'not-a-uid', b'1:2', b'1 0', b'1 1'):
            class InvalidSearch(FakeMailbox):
                def uid(self, command, *args):
                    if command == 'SEARCH':
                        self.calls.append((command, *args))
                        return 'OK', [value]
                    raise AssertionError('Invalid search UID must not be fetched')
            mail = InvalidSearch({})
            with self.subTest(value=value), patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), \
                 contextlib.redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
                module.GoogleAlertsCollector('user', 'password').fetch()
            self.assertTrue(mail.logged_out)
            self.assertEqual(len(mail.calls), 1)
        class MultipleSearchReplies(FakeMailbox):
            def uid(self, command, *args):
                if command == 'SEARCH':
                    return 'OK', [b'1', b'2']
                raise AssertionError('Ambiguous search must not fetch')
        mail = MultipleSearchReplies({})
        with patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), \
             contextlib.redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
            module.GoogleAlertsCollector('user', 'password').fetch()
        self.assertTrue(mail.logged_out)
        max_uid = b'4294967295'
        mail = FakeMailbox({max_uid: fixture_message('Google Alert', 'https://example.invalid/fixture')})
        with patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(len(module.GoogleAlertsCollector('user', 'password').fetch()['alerts']), 1)

    def test_disappearing_uid_fails_closed_without_fetching_another_body(self):
        module = load_collector()
        mail = FakeMailbox({
            b'100': fixture_message('Google Alert – removed', 'https://example.invalid/removed'),
            b'101': fixture_message('Private', 'https://example.invalid/unrelated'),
        }, missing_body={b'100'})
        with patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'incomplete or mismatch'):
                module.GoogleAlertsCollector('user', 'password').fetch()
        self.assertEqual([call[1] for call in mail.calls if call[0] == 'FETCH' and call[2] == '(BODY.PEEK[])'], [b'100'])
        self.assertTrue(mail.logged_out)

    def test_header_parse_failure_fails_closed_without_a_body_fetch(self):
        module = load_collector()
        mail = FakeMailbox({b'1': fixture_message('Google Alert', 'https://example.invalid/fixture')})
        collector = module.GoogleAlertsCollector('user', 'password')
        output = io.StringIO()
        with patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), \
             patch.object(collector, '_decode_mime', side_effect=ValueError('private-secret')), \
             contextlib.redirect_stdout(output):
            with self.assertRaisesRegex(RuntimeError, 'Mailbox header parse failed'):
                collector.fetch()
        self.assertFalse(any(call[0] == 'FETCH' and call[2] == '(BODY.PEEK[])' for call in mail.calls))
        self.assertNotIn('private-secret', output.getvalue())
        self.assertTrue(mail.logged_out)

    def test_search_and_fetch_errors_are_not_empty_successes_and_close_mailbox(self):
        module = load_collector()
        cases = [
            FakeMailbox({b'1': fixture_message('Google Alert', 'https://example.invalid/fixture')}, search_ok=False),
            FakeMailbox({b'1': fixture_message('Google Alert', 'https://example.invalid/fixture')}, fail_header={b'1'}),
            FakeMailbox({b'1': fixture_message('Google Alert', 'https://example.invalid/fixture')}, fail_body={b'1'}),
        ]
        for mail in cases:
            with self.subTest(mail=mail), patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), \
                 contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):
                    module.GoogleAlertsCollector('user', 'password').fetch()
                self.assertTrue(mail.logged_out)

    def test_empty_search_is_a_valid_empty_result(self):
        module = load_collector()
        mail = FakeMailbox({})
        with patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(module.GoogleAlertsCollector('user', 'password').fetch(), {'alerts': []})
        self.assertEqual(len(mail.calls), 1)
        self.assertTrue(mail.logged_out)

    def test_matching_subject_does_not_authenticate_sender(self):
        module = load_collector()
        header, full = fixture_message('Google Alert – fixture', 'https://example.invalid/fixture')
        # A forged message may match the subject and be fetched. This filter is
        # not an assertion about who actually sent or authenticated the email.
        full = b'From: not-google@example.invalid\r\n' + full
        mail = FakeMailbox({b'10': (header, full)})
        with patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), contextlib.redirect_stdout(io.StringIO()):
            result = module.GoogleAlertsCollector('user', 'password').fetch()
        self.assertEqual([call[1] for call in mail.calls if call[0] == 'FETCH' and call[2] == '(BODY.PEEK[])'], [b'10'])
        self.assertEqual(len(result['alerts']), 1)

    def test_multipart_html_is_preferred_and_declared_charset_is_decoded(self):
        module = load_collector()
        header, _ = fixture_message('Оповещение Google – Склад', '')
        message = EmailMessage()
        message['Subject'] = 'Оповещение Google – Склад'
        message.set_content('Plain alternative', charset='utf-8')
        message.add_alternative('<p>Новость</p>', subtype='html', charset='windows-1251')
        mail = FakeMailbox({b'11': (header, message.as_bytes())})
        collector = module.GoogleAlertsCollector('user', 'password')
        bodies = []
        with patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), \
             patch.object(collector, '_extract_links', side_effect=lambda body: bodies.append(body) or []), \
             contextlib.redirect_stdout(io.StringIO()):
            collector.fetch()
        self.assertEqual(len(bodies), 1)
        self.assertIn('Новость', bodies[0])
        self.assertNotIn('Plain alternative', bodies[0])

    def test_connection_failure_is_not_an_empty_success_and_hides_details(self):
        module = load_collector()
        output = io.StringIO()
        with patch.object(module.imaplib, 'IMAP4_SSL', side_effect=ValueError('private-secret')), contextlib.redirect_stdout(output):
            with self.assertRaises(RuntimeError): module.GoogleAlertsCollector('user', 'password').fetch()
        self.assertNotIn('private-secret', output.getvalue())

    def test_failed_select_closes_the_connection_and_hides_server_details(self):
        module = load_collector()
        mail = FakeMailbox({})
        mail.select = lambda *_args, **_kwargs: ('NO', [b'private-secret'])
        output = io.StringIO()
        with patch.object(module.imaplib, 'IMAP4_SSL', return_value=mail), contextlib.redirect_stdout(output):
            with self.assertRaises(RuntimeError):
                module.GoogleAlertsCollector('user', 'password').fetch()
        self.assertTrue(mail.logged_out)
        self.assertNotIn('private-secret', output.getvalue())

    def test_real_imaplib_wire_commands_use_uid_after_sequence_numbers_change(self):
        """Exercise Python's IMAP response parser using only a local socket pair."""
        module = load_collector()
        messages = {
            b'101': fixture_message('Private fixture', 'https://example.invalid/private'),
            b'102': fixture_message('Google Alert – fixture', 'https://example.invalid/alert'),
            b'103': fixture_message('Other fixture', 'https://example.invalid/other'),
        }
        client, server = socket.socketpair()
        client.settimeout(5)
        server.settimeout(5)
        commands = []
        server_errors = []

        def respond(sock):
            expunged = False
            try:
                sock.sendall(b'* OK synthetic server\r\n')
                with sock.makefile('rb') as stream:
                    while line := stream.readline():
                        tag, command = line.rstrip(b'\r\n').split(b' ', 1)
                        commands.append(command)
                        upper = command.upper()
                        if upper == b'CAPABILITY':
                            payload = b'* CAPABILITY IMAP4rev1\r\n'
                        elif upper.startswith(b'LOGIN '):
                            payload = b''
                        elif upper.startswith(b'EXAMINE '):
                            payload = b'* 3 EXISTS\r\n* OK [UIDVALIDITY 123] UIDs valid\r\n'
                        elif upper.startswith(b'UID SEARCH '):
                            payload = b'* SEARCH 101 102 103\r\n'
                        elif upper.startswith(b'UID FETCH '):
                            _uid, _fetch, uid, mode = command.split(b' ', 3)
                            if mode == b'(BODY.PEEK[HEADER.FIELDS (SUBJECT)])':
                                section, literal = b'HEADER.FIELDS (SUBJECT)', messages[uid][0]
                            elif mode == b'(BODY.PEEK[])':
                                section, literal = b'', messages[uid][1]
                            else:
                                raise AssertionError('Unexpected fetch mode')
                            payload = b''
                            if uid == b'102' and section:
                                # imaplib may return an unsolicited FLAGS update
                                # in the same FETCH response list as our literal.
                                payload += b'* 1 FETCH (FLAGS (\\Seen))\r\n'
                            if uid == b'102' and section == b'':
                                # Another session removes the first message between
                                # the header and body fetch; sequence numbers shift.
                                payload += b'* 1 EXPUNGE\r\n'
                                expunged = True
                            seq = {b'101': 1, b'102': 2, b'103': 3}[uid] - int(expunged)
                            prefix = b'* ' + str(seq).encode() + b' FETCH ('
                            # UID may appear on either side of a literal.
                            prefix += b'' if uid == b'102' else b'UID ' + uid + b' '
                            trailer = b' UID ' + uid + b')\r\n' if uid == b'102' else b')\r\n'
                            payload += (prefix + b'BODY[' + section + b'] {' +
                                        str(len(literal)).encode() + b'}\r\n' + literal + trailer)
                        elif upper == b'LOGOUT':
                            sock.sendall(b'* BYE synthetic logout\r\n' + tag + b' OK done\r\n')
                            break
                        else:
                            raise AssertionError('Unexpected IMAP command')
                        sock.sendall(payload + tag + b' OK done\r\n')
            except Exception as exc:
                server_errors.append(exc)
            finally:
                sock.close()

        thread = threading.Thread(target=respond, args=(server,), daemon=True)
        thread.start()

        class SocketIMAP(imaplib.IMAP4):
            def _create_socket(self, timeout):
                return client

        try:
            with patch.object(module.imaplib, 'IMAP4_SSL', side_effect=lambda _host: SocketIMAP()), \
                 contextlib.redirect_stdout(io.StringIO()):
                result = module.GoogleAlertsCollector('fixture', 'fixture').fetch()
        finally:
            client.close()
            thread.join(timeout=6)
            server.close()

        self.assertFalse(thread.is_alive(), 'synthetic IMAP server did not stop')
        self.assertEqual(server_errors, [])
        self.assertIn(b'EXAMINE INBOX', commands)
        self.assertEqual([item['link'] for item in result['alerts']], ['https://example.invalid/alert'])
        self.assertEqual([c for c in commands if c.endswith(b'(BODY.PEEK[])')], [b'UID FETCH 102 (BODY.PEEK[])'])
        self.assertEqual(len([c for c in commands if b'HEADER.FIELDS (SUBJECT)' in c]), 3)

    def test_private_scratch_does_not_touch_public_file_and_uses_restrictive_permissions(self):
        class Collector:
            def __init__(self, *_): pass
            def fetch(self): return {'alerts':[{'subject':'private-secret'}]}
        module = load_script(Collector)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); module.ROOT = root; (root/'data').mkdir()
            historical = root/'data/google_alerts.json'; historical.write_text('existing')
            with patch.dict(os.environ, {'GMAIL_USER':'fixture','GMAIL_PASSWORD':'fixture'}): module.main()
            output = root/'.local-news/google_alerts.json'
            self.assertEqual(json.loads(output.read_text())['alerts'][0]['subject'], 'private-secret')
            self.assertEqual(historical.read_text(), 'existing')
            if os.name == 'posix': self.assertEqual(output.stat().st_mode & 0o077, 0)
            self.assertEqual(list(output.parent.glob('*.tmp')), [])

    def test_collection_failure_preserves_previous_scratch_and_does_not_log_exception(self):
        class Collector:
            def __init__(self, *_): pass
            def fetch(self): raise RuntimeError('private-secret')
        module = load_script(Collector)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); module.ROOT = root; (root/'.local-news').mkdir()
            target = root/'.local-news/google_alerts.json'; target.write_text('previous')
            output = io.StringIO()
            with patch.dict(os.environ, {'GMAIL_USER':'fixture','GMAIL_PASSWORD':'fixture'}), contextlib.redirect_stdout(output):
                with self.assertRaises(SystemExit): module.main()
            self.assertEqual(target.read_text(), 'previous')
            self.assertNotIn('private-secret', output.getvalue())

    def test_header_failure_after_partial_collection_preserves_previous_scratch(self):
        collector_module = load_collector()
        script = load_script(collector_module.GoogleAlertsCollector)
        mail = FakeMailbox({
            b'1': fixture_message('Google Alert – fixture', 'https://example.invalid/alert'),
            b'2': fixture_message('Private', 'https://example.invalid/private'),
        }, fail_header={b'2'})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script.ROOT = root
            (root/'.local-news').mkdir()
            target = root/'.local-news/google_alerts.json'
            target.write_text('previous', encoding='utf-8')
            output = io.StringIO()
            with patch.object(collector_module.imaplib, 'IMAP4_SSL', return_value=mail), \
                 patch.dict(os.environ, {'GMAIL_USER': 'fixture', 'GMAIL_PASSWORD': 'fixture'}), \
                 contextlib.redirect_stdout(output):
                with self.assertRaises(SystemExit):
                    script.main()
            self.assertEqual(target.read_text(encoding='utf-8'), 'previous')
            self.assertTrue(mail.logged_out)
            self.assertNotIn('example.invalid', output.getvalue())

    def test_missing_fetch_after_partial_collection_preserves_previous_scratch(self):
        collector_module = load_collector()
        script = load_script(collector_module.GoogleAlertsCollector)
        # The second message disappears after SEARCH. An OK with no FETCH data
        # is indistinguishable from an incomplete server reply.
        mail = FakeMailbox({
            b'1': fixture_message('Google Alert – first', 'https://example.invalid/first'),
            b'2': (None, b''),
        })
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script.ROOT = root
            (root/'.local-news').mkdir()
            target = root/'.local-news/google_alerts.json'
            target.write_text('previous', encoding='utf-8')
            output = io.StringIO()
            with patch.object(collector_module.imaplib, 'IMAP4_SSL', return_value=mail), \
                 patch.dict(os.environ, {'GMAIL_USER': 'fixture', 'GMAIL_PASSWORD': 'fixture'}), \
                 contextlib.redirect_stdout(output):
                with self.assertRaises(SystemExit):
                    script.main()
            self.assertEqual(target.read_text(encoding='utf-8'), 'previous')
            self.assertTrue(mail.logged_out)
            self.assertNotIn('example.invalid', output.getvalue())
            self.assertFalse(any(call[0] == 'FETCH' and call[1] == b'2' and call[2] == '(BODY.PEEK[])'
                                 for call in mail.calls))

    def test_workflows_do_not_request_mailbox_credentials_or_collect_alerts(self):
        # The existing collector may still be run explicitly outside Actions.
        # This checks the known entry points, not arbitrary obfuscated commands.
        directory = ROOT/'.github/workflows'
        workflows = sorted([*directory.glob('*.yml'), *directory.glob('*.yaml')])
        self.assertTrue(workflows)
        for path in workflows:
            with self.subTest(workflow=path.name):
                text = path.read_text()
                self.assertNotIn('secrets.GMAIL_USER', text)
                self.assertNotIn('secrets.GMAIL_PASSWORD', text)
                self.assertNotIn('scripts/collect_google_alerts.py', text)
                self.assertNotIn('collectors.google_alerts', text)
        self.assertIn('python scripts/fetch_news.py', (directory/'update_news.yml').read_text())

    def test_git_pages_and_workflow_exclude_scratch_from_publication(self):
        self.assertIn('/.local-news/', (ROOT/'.gitignore').read_text())
        self.assertIn('  - .local-news', (ROOT/'_config.yml').read_text())
        self.assertIn('  - data/google_alerts.json', (ROOT/'_config.yml').read_text())
        workflow = (ROOT/'.github/workflows/update_news.yml').read_text()
        self.assertIn('git add data/news.json trends.html sitemap.xml rss.xml', workflow)
        self.assertNotIn('git add data/', workflow.replace('git add data/news.json', ''))
        result = subprocess.run(['git', 'check-ignore', '-q', '.local-news/google_alerts.json'], cwd=ROOT)
        self.assertEqual(result.returncode, 0)

if __name__ == '__main__': unittest.main()
