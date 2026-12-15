import imaplib
import email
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
        try:
            # A bounded socket keeps a blackholed IMAP path from stalling
            # the whole Update News job for hours.
            mail = imaplib.IMAP4_SSL(self.imap_server, timeout=30)
            mail.login(self.email_user, self.email_password)
            status, _ = mail.select("INBOX", readonly=True)
            if status != "OK":
                raise RuntimeError("Unable to select mailbox")
            print(f"✅ Подключено к IMAP {self.imap_server}")
            return mail
        except Exception:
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

        # 3. Markdown ссылки
        md_links = re.findall(r'\[[^\]]*\]\((https?://[^\)]+)\)', body)
        links.extend(md_links)

        # 4. Простые URL в тексте
        url_pattern = r'https?://[^\s<>"\'\)]+'
        raw_urls = re.findall(url_pattern, body)
        links.extend(raw_urls)

        # Удаляем дубликаты
        seen = set()
        unique_links = []
        for link in links:
            if link not in seen:
                seen.add(link)
                unique_links.append(link)

        # Очистка ссылок Google Alert и фильтрация
        clean = []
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
                if is_valid_link(link):
                    clean.append(link)
        return clean

    def fetch(self, since_days=7):
        result = {"alerts": []}
        mail = self._connect()
        if not mail:
            raise RuntimeError("Unable to connect to mailbox")

        date_since = (datetime.now() - timedelta(days=since_days)).strftime("%d-%b-%Y")
        search_criteria = f'(SINCE "{date_since}")'
        print(f"🔍 Поиск писем: {search_criteria}")

        typ, data = mail.search(None, search_criteria)
        if typ != "OK":
            print("❌ Ошибка поиска писем")
            mail.logout()
            raise RuntimeError("Mailbox search failed")

        email_ids = data[0].split()
        print(f"📧 Найдено писем: {len(email_ids)}")

        processed = 0
        for num in email_ids:
            typ, msg_data = mail.fetch(num, "(BODY.PEEK[])")
            if typ != "OK":
                continue
            for response_part in msg_data:
                if isinstance(response_part, tuple):
                    msg = email.message_from_bytes(response_part[1])
                    subject = self._decode_mime(msg.get("Subject", ""))
                    if "Google Alert" not in subject and "Оповещение Google" not in subject:
                        continue
                    keyword = self._extract_keyword(subject)
                    body = ""
                    if msg.is_multipart():
                        for part in msg.walk():
                            if part.get_content_type() == "text/html":
                                payload = part.get_payload(decode=True)
                                body = payload.decode("utf-8", errors="ignore")
                                break
                        if not body:
                            for part in msg.walk():
                                if part.get_content_type() == "text/plain":
                                    payload = part.get_payload(decode=True)
                                    body = payload.decode("utf-8", errors="ignore")
                                    break
                    else:
                        payload = msg.get_payload(decode=True)
                        body = payload.decode("utf-8", errors="ignore")

                    links = self._extract_links(body)
                    if links:
                        print(f"   Из письма извлечено ссылок: {len(links)}")
                    else:
                        print('   В письме не найдено ссылок')
                    for link in links:
                        result["alerts"].append({
                            "link": link,
                            "source": "Google Alert",
                            "subject": subject,
                            "keyword": keyword,
                            "date": datetime.now().isoformat()
                        })
                    processed += 1
                    if processed >= 5:
                        break
        mail.logout()
        print(f"✅ Всего собрано ссылок: {len(result['alerts'])}")
        return result
