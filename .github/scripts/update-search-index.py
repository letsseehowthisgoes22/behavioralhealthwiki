"""Build the public sitemap and llms.txt from the tracked HTML pages."""

from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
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


class Metadata(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.canonicals = []
        self.description = ""
        self.title = ""
        self.in_title = False
        self.excluded = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "title":
            self.in_title = True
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

    def handle_data(self, text):
        if self.in_title:
            self.title += text


@dataclass(frozen=True)
class Page:
    url: str
    title: str
    description: str
    section: str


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
        pages.append(Page(url, title, description, section))
    return pages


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
    write_sitemap(pages)
    write_llms(pages)
    print(f"Updated sitemap.xml and llms.txt with {len(pages)} canonical pages.")
