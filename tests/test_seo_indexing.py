"""SEO-инварианты индексации: sitemap, noindex, canonical, title/description/og.

Защита от регрессий аудита scm-news.ru (253 URL vs 80 живых, битые canonical,
noindex на публичных страницах, дубли титулов):
  * каждый URL sitemap.xml существует на диске;
  * ни одна страница из sitemap не помечена noindex;
  * у каждой страницы из sitemap есть title, description, canonical, og:title;
  * все canonical-цели существуют;
  * технические страницы обязаны быть noindex, публичные — index;
  * robots.txt объявляет Sitemap.
"""
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BASE = "https://scm-news.ru"

# Страницы, которые обязаны быть спрятаны от индекса (техника/демо/аппы).
NOINDEX_REQUIRED = {
    "404.html",
    "admin.html",
    "login.html",
    "offline.html",
    "cabinet.html",
    "hh-oauth-callback.html",
    "avariya.html",
    "kabinet-demo.html",
    "kabinet-demo/index.html",
    # тонкие дубли с canonical-перенаправлением на scm-platform/* (контент вернётся позже)
    "auditor.html",
    "checklist.html",
    # локальные инструменты платформы (LOCAL_TOOLS в audit_site_structure)
    "scm-platform/branches.html",
    "scm-platform/kpi-center.html",
}
# Публичные контентные страницы, которые обязаны быть проиндексированы.
INDEX_REQUIRED = {
    "digest.html",
    "tags.html",
    "kpi-center.html",
    "vizitka.html",
    "reviews.html",
    "scm-platform/library.html",
    "scm-platform/processes.html",
    "scm-platform/standards.html",
    "scm-platform/inventory-methodology.html",
    "scm-platform/checklists.html",
    "scm-platform/calculators.html",
    "scm-platform/auditor.html",
    "scm-platform/roadmap.html",
}


def _path_for_loc(loc: str) -> Path:
    """/ → index.html; /x.html → x.html; /dir/ → dir/index.html."""
    rel = loc[len(BASE):] if loc.startswith(BASE) else loc
    rel = rel.strip("/")
    if not rel:
        return REPO_ROOT / "index.html"
    direct = REPO_ROOT / rel
    if direct.suffix == ".html":
        return direct
    if direct.is_dir():
        return direct / "index.html"
    return REPO_ROOT / (rel + ".html")


class SitemapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sm_text = (REPO_ROOT / "sitemap.xml").read_text(encoding="utf-8")
        cls.locs = re.findall(rf"<loc>{re.escape(BASE)}([^<]*)</loc>", cls.sm_text)

    def test_sitemap_not_empty(self):
        # Sitemap курируется вручную: только страницы, проходящие строгий
        # стандарт (исполнительная навигация, карточки, JSON-LD, ссылочный пол).
        self.assertGreaterEqual(len(self.locs), 50)

    def test_every_sitemap_url_exists(self):
        missing = [loc for loc in self.locs if not _path_for_loc(loc).is_file()]
        self.assertEqual(missing, [], f"битые URL в sitemap: {missing}")

    def test_sitemap_pages_are_indexable_and_marked_up(self):
        problems = []
        for loc in self.locs:
            f = _path_for_loc(loc)
            if not f.is_file():
                continue  # покрыто test_every_sitemap_url_exists
            t = f.read_text(encoding="utf-8", errors="replace")
            head = t[: t.find("</head>") + 7] if "</head>" in t else t[:20000]
            name = loc or "/"
            if "noindex" in head:
                problems.append(f"{name}: noindex в sitemap")
            if not re.search(r"<title>[^<]{10,}", head):
                problems.append(f"{name}: нет title")
            if not re.search(r'<meta name="description" content="[^"]{20,}', head):
                problems.append(f"{name}: нет description(≥20)")
            if 'rel="canonical"' not in head:
                problems.append(f"{name}: нет canonical")
            if 'property="og:title"' not in head:
                problems.append(f"{name}: нет og:title")
        self.assertEqual(problems, [], "страницы sitemap без разметки:\n" + "\n".join(problems))

    def test_canonical_targets_exist(self):
        bad = []
        for f in REPO_ROOT.rglob("*.html"):
            if ".git" in f.parts or "node_modules" in f.parts:
                continue
            t = f.read_text(encoding="utf-8", errors="replace")
            for url in re.findall(r'rel="canonical" href="([^"]+)"', t):
                if url.startswith(BASE) and not _path_for_loc(url).is_file():
                    bad.append(f"{f.relative_to(REPO_ROOT)} → {url}")
        self.assertEqual(bad, [], f"битые canonical-цели: {bad}")

    def test_no_duplicate_titles(self):
        titles = []
        for f in REPO_ROOT.rglob("*.html"):
            if ".git" in f.parts or "node_modules" in f.parts:
                continue
            t = f.read_text(encoding="utf-8", errors="replace")
            head = t[: t.find("</head>") + 7] if "</head>" in t else t[:20000]
            m = re.search(r"<title>([^<]{10,})", head)
            if m:
                titles.append(m.group(1).strip())
        dupes = sorted({x for x in titles if titles.count(x) > 1})
        self.assertEqual(dupes, [], f"дубли title: {dupes}")


class RobotsPolicyTests(unittest.TestCase):
    def test_robots_declares_sitemap(self):
        robots = (REPO_ROOT / "robots.txt").read_text(encoding="utf-8")
        self.assertIn(f"Sitemap: {BASE}/sitemap.xml", robots)

    def test_technical_pages_noindex(self):
        missing = []
        for rel in sorted(NOINDEX_REQUIRED):
            f = REPO_ROOT / rel
            self.assertTrue(f.is_file(), f"нет файла {rel}")
            if "noindex" not in f.read_text(encoding="utf-8", errors="replace"):
                missing.append(rel)
        self.assertEqual(missing, [], f"технические страницы без noindex: {missing}")

    def test_public_pages_indexable(self):
        wrongly_hidden = []
        for rel in sorted(INDEX_REQUIRED):
            f = REPO_ROOT / rel
            self.assertTrue(f.is_file(), f"нет файла {rel}")
            if "noindex" in f.read_text(encoding="utf-8", errors="replace"):
                wrongly_hidden.append(rel)
        self.assertEqual(wrongly_hidden, [], f"публичные страницы под noindex: {wrongly_hidden}")

    def test_noindex_pages_not_in_sitemap(self):
        sm = (REPO_ROOT / "sitemap.xml").read_text(encoding="utf-8")
        locs = re.findall(rf"<loc>{re.escape(BASE)}([^<]*)</loc>", sm)
        clash = []
        for loc in locs:
            f = _path_for_loc(loc)
            if f.is_file() and "noindex" in f.read_text(encoding="utf-8", errors="replace"):
                clash.append(loc)
        self.assertEqual(clash, [], f"noindex-страницы в sitemap: {clash}")


if __name__ == "__main__":
    unittest.main()
