"""Build breadcrumbs, the public sitemap, and llms.txt from tracked HTML pages."""

from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from subprocess import check_output
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[2]
SITE = "https://behavioralhealthwiki.com"
SITEMAP_URL = f"{SITE}/sitemap.xml"
SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"

SECTIONS = {
    "reference": "Start here and core references",
    "conditions": "Conditions and symptoms",
    "levels-of-care": "Levels of care and treatment types",
    "find-treatment": "Choosing and evaluating treatment",
    "states": "Behavioral health by state",
    "state-treatment": "State treatment provider directories",
    "crisis-guides": "Crisis guides",
    "parents-family": "Parents and family",
    "school-education": "School and education",
    "insurance-costs-rights": "Insurance, costs, and rights",
    "medications-pharmacotherapy": "Medications and pharmacotherapy",
    "laws-privacy-safety": "Laws, privacy, and safety",
    "advisors-fiduciaries": "Advisors and fiduciaries",
    "dictionary": "Dictionary and key concepts",
}

BREADCRUMB_LABELS = {
    "index.html": "Home",
    "about.html": "About",
    "treatment-programs.html": "Treatment Programs",
    "advisors-fiduciaries/index.html": "Advisors & Fiduciaries",
    "conditions/index.html": "Conditions",
    "crisis-guides/index.html": "Crisis Guides",
    "dictionary/index.html": "Dictionary",
    "find-treatment/index.html": "Find Treatment",
    "levels-of-care/index.html": "Levels of Care",
    "medications-pharmacotherapy/index.html": "Medications & Pharmacotherapy",
    "states/index.html": "States",
}

BREADCRUMB_DATA = re.compile(
    r'^[ \t]*<script type="application/ld\+json" id="breadcrumb-structured-data">.*?</script>\n',
    re.MULTILINE | re.DOTALL,
)
BREADCRUMB_NAV = re.compile(
    r'^[ \t]*<nav class="breadcrumbs" aria-label="Breadcrumb">.*?</nav>\n',
    re.MULTILINE | re.DOTALL,
)


class Metadata(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.canonicals = []
        self.description = ""
        self.title = ""
        self.in_title = False
        self.heading = ""
        self.in_heading = False
        self.excluded = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "h1":
            self.in_heading = True
        if tag == "link" and "canonical" in (attributes.get("rel") or "").lower().split():
            self.canonicals.append(attributes.get("href"))
        if tag == "meta":
            name = (attributes.get("name") or "").lower()
            content = attributes.get("content") or ""
            if name == "description":
                self.description = content
            if name in {"robots", "googlebot"} and "noindex" in content.lower().replace(",", " ").split():
                self.excluded = True
            if (attributes.get("http-equiv") or "").lower() == "refresh":
                self.excluded = True

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag == "h1":
            self.in_heading = False

    def handle_data(self, text):
        if self.in_title:
            self.title += text
        if self.in_heading:
            self.heading += text


@dataclass(frozen=True)
class Page:
    path: Path
    url: str
    title: str
    description: str
    section: str
    breadcrumb_label: str


def breadcrumb_label(path, heading):
    if path.name == "treatment-centers.html":
        return "Treatment Centers"
    if len(path.parts) == 3 and path.parts[0] == "states" and path.name == "index.html":
        return heading.removeprefix("Behavioral Health in ")
    return BREADCRUMB_LABELS.get(path.as_posix(), heading)


def page_catalog():
    tracked = check_output(["git", "ls-files", "-z", "--", "*.html"], cwd=ROOT).decode("utf-8")
    pages = []
    seen = set()
    for filename in filter(None, tracked.split("\0")):
        path = Path(filename)
        meta = Metadata((ROOT / path).read_text(encoding="utf-8"))
        if meta.excluded:
            continue

        route = f"{SITE}/{path.as_posix()}"
        expected = {route.removesuffix("index.html")} if path.name == "index.html" else {route, route.removesuffix(".html")}
        if len(meta.canonicals) != 1 or meta.canonicals[0] not in expected:
            raise ValueError(f"Invalid canonical URL in {filename}: {meta.canonicals}")
        url = meta.canonicals[0]
        if url in seen:
            raise ValueError(f"Duplicate canonical URL: {url}")
        seen.add(url)

        title = " ".join(meta.title.split()).removesuffix(" — Behavioral Health Wiki")
        description = " ".join(meta.description.split())
        if not title or not description:
            raise ValueError(f"Missing title or description in {filename}")
        section = path.parts[0] if len(path.parts) > 1 else "reference"
        if path.name == "treatment-centers.html":
            section = "state-treatment"
        if section not in SECTIONS:
            raise ValueError(f"No llms.txt section configured for {filename}")
        heading = " ".join(meta.heading.split()) or title
        pages.append(Page(path, url, title, description, section, breadcrumb_label(path, heading)))
    return pages


def add_breadcrumbs(html, trail):
    html = BREADCRUMB_NAV.sub("", BREADCRUMB_DATA.sub("", html))
    head_end = re.search(r"(?m)^[ \t]*</head>", html)
    main_start = re.search(r"(?m)^([ \t]*)<main\b[^>]*>[ \t]*\n", html)
    if not head_end or not main_start:
        raise ValueError(f"Could not place breadcrumbs in {trail[-1].path}")

    items = [
        {"@type": "ListItem", "position": position, "name": page.breadcrumb_label, "item": page.url}
        for position, page in enumerate(trail, start=1)
    ]
    schema = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": items,
    }
    schema_json = json.dumps(schema, ensure_ascii=False, indent=4).replace("<", "\\u003c")
    schema_body = "\n".join(f"    {line}" for line in schema_json.splitlines())
    schema_block = f'    <script type="application/ld+json" id="breadcrumb-structured-data">\n{schema_body}\n    </script>\n'

    indent = main_start[1] + "    "
    lines = [f'{indent}<nav class="breadcrumbs" aria-label="Breadcrumb">', f"{indent}    <ol>"]
    for page in trail[:-1]:
        href = escape(page.url.removeprefix(SITE))
        lines.append(f'{indent}        <li><a href="{href}">{escape(page.breadcrumb_label)}</a></li>')
    lines.append(f'{indent}        <li aria-current="page">{escape(trail[-1].breadcrumb_label)}</li>')
    lines.extend((f"{indent}    </ol>", f"{indent}</nav>"))
    navigation = "\n".join(lines) + "\n"

    return html[:head_end.start()] + schema_block + html[head_end.start():main_start.end()] + navigation + html[main_start.end():]


def write_breadcrumbs(pages):
    by_path = {page.path: page for page in pages}
    changed = {}
    for page in pages:
        if page.path == Path("index.html"):
            continue
        ancestors = [parent / "index.html" for parent in reversed(page.path.parents)]
        trail = [by_path[path] for path in ancestors if path in by_path and path != page.path] + [page]
        path = ROOT / page.path
        original = path.read_text(encoding="utf-8")
        updated = add_breadcrumbs(original, trail)
        if updated != original:
            changed[path] = updated
    for path, html in changed.items():
        path.write_text(html, encoding="utf-8")
    return len(changed)


def write_sitemap(pages):
    ElementTree.register_namespace("", SITEMAP_NS)
    root = ElementTree.Element(f"{{{SITEMAP_NS}}}urlset")
    for page in sorted(pages, key=lambda item: item.url):
        entry = ElementTree.SubElement(root, f"{{{SITEMAP_NS}}}url")
        ElementTree.SubElement(entry, f"{{{SITEMAP_NS}}}loc").text = page.url
    ElementTree.indent(root, space="  ")
    (ROOT / "sitemap.xml").write_bytes(ElementTree.tostring(root, encoding="UTF-8", xml_declaration=True) + b"\n")


def write_llms(pages):
    lines = [
        "# Behavioral Health Wiki",
        "",
        "> A public reference on addiction medicine, mental health, levels of care, treatment access, family support, and behavioral health policy.",
        "",
        "The Wiki serves clinicians, families, advisors, educators, and researchers. Use the topic guides for explanations and sources. State guides cover care access and policy. State provider directories list programs and link to their websites where available.",
    ]
    for section, heading in SECTIONS.items():
        lines.extend(("", f"## {heading}", ""))
        if section == "reference":
            lines.append(f"- [XML Sitemap]({SITEMAP_URL}): All public canonical URLs in XML format.")
        section_pages = sorted((page for page in pages if page.section == section), key=lambda page: page.url)
        for page in section_pages:
            title = page.title.replace("[", r"\[").replace("]", r"\]")
            lines.append(f"- [{title}]({page.url}): {page.description}")
    (ROOT / "llms.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    pages = page_catalog()
    changed = write_breadcrumbs(pages)
    write_sitemap(pages)
    write_llms(pages)
    print(f"Updated breadcrumbs on {changed} pages.")
    print(f"Updated sitemap.xml and llms.txt with {len(pages)} canonical pages.")
