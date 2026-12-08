import imaplib
import email
import html
import re
import json
import os
import urllib.parse
from email.header import decode_header
from datetime import datetime, timedelta
from typing import List, Dict
from bs4 import BeautifulSoup

def is_valid_link(link: str) -> bool:
    """
    Проверяет, что ссылка не является служебной и не ведёт на статический файл.
    """
    link_lower = link.lower()

    # Исключаем служебные ссылки Google, схему, статику
    banned_terms = [
        'google.com/alerts',
        'google.com/support',
        'schema.org',
        'mail.google.com',
        'accounts.google.com',
        'gstatic.com',           # изображения, шрифты Google
        'googleapis.com',        # API, стили
        'fonts.googleapis.com',
        'fonts.gstatic.com',
        'yandex.net',
        'yandex.st',
        'mc.yandex.ru',          # метрика
        'google-analytics.com',
        'googletagmanager.com'
    ]
    for banned in banned_terms:
        if banned in link_lower:
            return False

    # Исключаем ссылки, заканчивающиеся на расширения статических файлов
    static_extensions = ('.png', '.jpg', '.jpeg', '.gif', '.svg', '.ico',
                         '.css', '.js', '.json', '.xml', '.txt', '.pdf')
    if link_lower.endswith(static_extensions):
        return False

    # Все остальные ссылки считаем валидными
    return True


class GoogleAlertsCollector:
    def __init__(self, email_user, email_password, imap_server="imap.gmail.com"):
        self.email_user = email_user
        self.email_password = email_password
        self.imap_server = imap_server

    def _connect(self):
        mail = None
        try:
            mail = imaplib.IMAP4_SSL(self.imap_server)
            mail.login(self.email_user, self.email_password)
            status, _ = mail.select("INBOX", readonly=True)
            if status != "OK":
                raise RuntimeError("Unable to select mailbox")
            print("✅ Подключено к IMAP в режиме только для чтения")
            return mail
        except Exception:
            if mail is not None:
                try:
                    mail.logout()
                except Exception:
                    pass
            print("❌ Ошибка IMAP; подробности скрыты")
            return None

    def _decode_mime(self, value):
        if value is None:
            return ""
        decoded_parts = decode_header(value)
        result = []
        for part, encoding in decoded_parts:
            if isinstance(part, bytes):
                try:
                    if encoding:
                        result.append(part.decode(encoding))
                    else:
                        result.append(part.decode("utf-8", errors="replace"))
                except:
                    result.append(part.decode("utf-8", errors="replace"))
            else:
                result.append(part)
        return " ".join(result)

    def _extract_keyword(self, subject: str) -> str:
        match = re.search(r'[–—]\s*([^–—]+?)$', subject)
        if match:
            keyword = match.group(1).strip()
            keyword = keyword.strip('"')
            return keyword
        for prefix in ["Google Alert – ", "Оповещение Google – ", "Оповещение Google – "]:
            if subject.startswith(prefix):
                return subject.replace(prefix, "").strip()
        return "unknown"

    def _extract_links(self, body):
        import json
        links = []

        # 1. Ищем JSON-блок с данными письма
        script_pattern = r'<script[^>]*data-scope="inboxmarkup"[^>]*type="application/json"[^>]*>(.*?)</script>'
        match = re.search(script_pattern, body, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(1))
                # Рекурсивно собираем все строки, начинающиеся с http
                def extract_urls(obj):
                    if isinstance(obj, dict):
                        for key, value in obj.items():
                            if isinstance(value, str) and value.startswith('http'):
                                links.append(value)
                            else:
                                extract_urls(value)
                    elif isinstance(obj, list):
                        for item in obj:
                            extract_urls(item)
                    elif isinstance(obj, str) and obj.startswith('http'):
                        links.append(obj)

                extract_urls(data)
            except Exception:
                print("Ошибка парсинга JSON письма; подробности скрыты")

        # 2. Если JSON не нашёлся, пробуем обычный HTML (старый формат)
        if not links:
            soup = BeautifulSoup(body, 'html.parser')
            for a in soup.find_all('a', href=True):
                href = a['href']
                if href.startswith('http'):
                    links.append(href)

        # 3. Markdown и простые URL в тексте.
        md_links = re.findall(r'\[[^\]]*\]\((https?://[^\)]+)\)', body)
        url_pattern = r'https?://[^\s<>"\'\)]+'
        raw_urls = re.findall(url_pattern, body)
        parsed_links = set(links)
        for link in md_links + raw_urls:
            # HTML attributes can appear again in the raw scan with '&amp;'.
            # Discard that spelling only when a parser already produced the
            # decoded URL; otherwise preserve the literal text as a candidate.
            decoded = html.unescape(link)
            if decoded != link and decoded in parsed_links:
                continue
            links.append(link)

        # Удаляем дубликаты
        seen = set()
        unique_links = []
        for link in links:
            if link not in seen:
                seen.add(link)
                unique_links.append(link)

        # Очистка ссылок Google Alert и фильтрация
        clean = []
        clean_seen = set()
        for link in unique_links:
            # Раскрываем обёртки Google
            if "google.com/url?" in link:
                # Ищем либо q=, либо url=
                q_match = re.search(r'[?&](?:q|url)=([^&]+)', link)
                if q_match:
                    link = q_match.group(1)
                    try:
                        link = urllib.parse.unquote(link)
                    except:
                        pass
                else:
                    # Если не нашли параметров, возможно, это просто служебная ссылка – пропускаем
                    continue
            if link.startswith("http") and not link.startswith("https://www.google.com"):
                link = link.rstrip('.,:;!?)]')
                if is_valid_link(link) and link not in clean_seen:
                    clean_seen.add(link)
                    clean.append(link)
        return clean

    @staticmethod
    def _fetch_top_level(metadata):
        """Mark top-level FETCH metadata positions, ignoring quoted and nested data.

        This is deliberately a conservative check, not a general IMAP parser.
        The message literal itself is never included in metadata.
        """
        if not re.match(rb'^\d+\s+\(', metadata):
            return None
        positions = bytearray(len(metadata))
        depth = brackets = 0
        quoted = escaped = root_started = False
        for index, char in enumerate(metadata):
            if root_started and depth == 0 and char not in b' \t\r\n':
                return None
            if quoted:
                if escaped:
                    escaped = False
                elif char == ord('\\'):
                    escaped = True
                elif char == ord('"'):
                    quoted = False
                continue
            if depth == 1 and brackets == 0:
                positions[index] = 1
            if char == ord('"'):
                quoted = True
            elif char == ord('['):
                brackets += 1
            elif char == ord(']'):
                brackets -= 1
                if brackets < 0:
                    return None
            elif not brackets and char == ord('('):
                if depth == 0:
                    root_started = True
                depth += 1
            elif not brackets and char == ord(')'):
                depth -= 1
                if depth < 0:
                    return None
        return positions if depth == 0 and brackets == 0 and not quoted else None

    @staticmethod
    def _fetch_bytes(data, uid, section):
        """Return one verified UID/section literal, failing on an incomplete reply.

        imaplib represents a literal as (prefix, bytes), followed by its trailer.
        UID can be before or after the literal; unsolicited FETCHes can be mixed
        in. A missing reply may mean a deleted UID, but it cannot be distinguished
        from an incomplete response, so fail rather than save partial results.
        """
        if not isinstance(data, (list, tuple)):
            raise RuntimeError("Mailbox FETCH response invalid")
        found = None
        for index, part in enumerate(data):
            if not isinstance(part, tuple):
                continue
            if len(part) != 2 or not all(isinstance(item, bytes) for item in part):
                raise RuntimeError("Mailbox FETCH response invalid")
            prefix, literal = part
            trailer = data[index + 1] if index + 1 < len(data) and isinstance(data[index + 1], bytes) else b''
            metadata = prefix + b' ' + trailer
            positions = GoogleAlertsCollector._fetch_top_level(metadata)
            if positions is None:
                continue
            uids = [match.group(2) for match in re.finditer(
                rb'(?:^|[\s(])(UID\s+(\d+))(?=[\s)]|$)', metadata, re.IGNORECASE
            ) if positions[match.start(1)]]
            sections = [match for match in re.finditer(section, prefix, re.IGNORECASE)
                        if positions[match.start()]]
            if len(uids) != 1 or uids[0] != uid or len(sections) != 1:
                continue
            size = re.fullmatch(rb'\s+\{(\d+)\}\s*', prefix[sections[0].end():])
            if not size or int(size.group(1)) != len(literal) or found is not None:
                raise RuntimeError("Mailbox FETCH response ambiguous")
            found = literal
        if found is None:
            raise RuntimeError("Mailbox FETCH response incomplete or mismatch")
        return found

    @staticmethod
    def _is_alert_subject(subject):
        # This is only a relevance filter, NOT sender authentication. Another
        # message can have the same subject and will then have its body fetched.
        return "Google Alert" in subject or "Оповещение Google" in subject

    @staticmethod
    def _decode_body_part(part):
        payload = part.get_payload(decode=True)
        if not isinstance(payload, bytes):
            return ""
        charset = part.get_content_charset() or "utf-8"
        try:
            return payload.decode(charset, errors="replace")
        except LookupError:
            return payload.decode("utf-8", errors="replace")

    def fetch(self, since_days=7):
        result = {"alerts": []}
        mail = self._connect()
        if not mail:
            raise RuntimeError("Unable to connect to mailbox")

        try:
            date_since = (datetime.now() - timedelta(days=since_days)).strftime("%d-%b-%Y")
            search_criteria = f'(SINCE "{date_since}")'

            # Sequence numbers can change if another session expunges a message.
            # UIDs keep the header and body fetch tied to the same message.
            typ, data = mail.uid("SEARCH", None, search_criteria)
            if (typ != "OK" or not isinstance(data, (list, tuple)) or len(data) != 1 or
                    not isinstance(data[0], bytes)):
                raise RuntimeError("Mailbox search failed")
            uids = data[0].split()
            if (len(uids) != len(set(uids)) or any(
                    not uid.isdigit() or uid.startswith(b'0') or len(uid) > 10 or int(uid) > 0xffffffff
                    for uid in uids)):
                raise RuntimeError("Mailbox search returned an invalid UID")

            for uid in uids:
                typ, header_data = mail.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (SUBJECT)])")
                if typ != "OK":
                    raise RuntimeError("Mailbox header fetch failed")
                header_bytes = self._fetch_bytes(
                    header_data, uid, rb'\bBODY\[HEADER\.FIELDS\s+\(\s*SUBJECT\s*\)\]'
                )
                try:
                    header = email.message_from_bytes(header_bytes)
                    subject = self._decode_mime(header.get("Subject", ""))
                except Exception:
                    # A malformed header is not permission to read its body,
                    # and an incomplete collection must not replace the last one.
                    raise RuntimeError("Mailbox header parse failed") from None
                if not self._is_alert_subject(subject):
                    continue

                typ, msg_data = mail.uid("FETCH", uid, "(BODY.PEEK[])")
                if typ != "OK":
                    raise RuntimeError("Mailbox message fetch failed")
                message_bytes = self._fetch_bytes(msg_data, uid, rb'\bBODY\[\]')
                msg = email.message_from_bytes(message_bytes)
                full_subject = self._decode_mime(msg.get("Subject", ""))
                if full_subject != subject:
                    # Message content is expected to be immutable for this UID.
                    raise RuntimeError("Mailbox subject mismatch")

                keyword = self._extract_keyword(subject)
                body = ""
                if msg.is_multipart():
                    for content_type in ("text/html", "text/plain"):
                        for part in msg.walk():
                            if part.get_content_type() == content_type:
                                body = self._decode_body_part(part)
                                if body:
                                    break
                        if body:
                            break
                else:
                    body = self._decode_body_part(msg)

                links = self._extract_links(body)
                for link in links:
                    result["alerts"].append({
                        "link": link,
                        "source": "Google Alert",
                        "subject": subject,
                        "keyword": keyword,
                        "date": datetime.now().isoformat()
                    })
        finally:
            # Do not let a server's response leak details or mask a fetch error.
            try:
                mail.logout()
            except Exception:
                pass

        print(f"✅ Всего собрано ссылок: {len(result['alerts'])}")
        return result
