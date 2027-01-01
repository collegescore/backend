"""Read college records out of saved CeDaR pages (lists and college pages)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union

_VOID_TAGS = set(
    "area base br col embed hr img input link meta param source track wbr".split()
)
_STATES = {
    name: code
    for code, name in (
        pair.split("=")
        for pair in (
            "AL=Alabama|AK=Alaska|AS=American Samoa|AZ=Arizona|AR=Arkansas|"
            "CA=California|CO=Colorado|CT=Connecticut|DE=Delaware|"
            "DC=District of Columbia|FM=Federation of Micronesia|FL=Florida|"
            "GA=Georgia|GU=Guam|HI=Hawaii|ID=Idaho|IL=Illinois|IN=Indiana|IA=Iowa|"
            "KS=Kansas|KY=Kentucky|LA=Louisiana|ME=Maine|MH=Marshall Islands|"
            "MD=Maryland|MA=Massachusetts|MI=Michigan|MN=Minnesota|MS=Mississippi|"
            "MO=Missouri|MT=Montana|NE=Nebraska|NV=Nevada|NH=New Hampshire|"
            "NJ=New Jersey|NM=New Mexico|NY=New York|NC=North Carolina|"
            "ND=North Dakota|MP=Northern Mariana Islands|OH=Ohio|OK=Oklahoma|"
            "OR=Oregon|PW=Palau|PA=Pennsylvania|PR=Puerto Rico|RI=Rhode Island|"
            "SC=South Carolina|SD=South Dakota|TN=Tennessee|TX=Texas|"
            "VI=U.S. Virgin Islands|UT=Utah|VT=Vermont|VA=Virginia|WA=Washington|"
            "WV=West Virginia|WI=Wisconsin|WY=Wyoming"
        ).split("|")
    )
}
_ACCOMMODATION_TABLES = (
    "Academic accommodations",
    "Programmatic accommodations",
    "Other accommodations",
)
_ACCESS_TABLE = "Campus access"


@dataclass
class Node:
    tag: str
    attrs: Dict[str, str] = field(default_factory=dict)
    children: List[Union["Node", str]] = field(default_factory=list)

    def walk(self) -> Iterator["Node"]:
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def find_all(self, tag: str = "", css: str = "") -> List["Node"]:
        return [
            node
            for node in self.walk()
            if (not tag or node.tag == tag)
            and (not css or css in node.attrs.get("class", "").split())
        ]

    def find(self, tag: str = "", css: str = "") -> Optional["Node"]:
        return next(iter(self.find_all(tag, css)), None)

    def text(self) -> str:
        parts = [c if isinstance(c, str) else c.text() for c in self.children]
        return " ".join(" ".join(parts).split())


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.root = Node("root")
        self.open = [self.root]

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        node = Node(tag, {key: value or "" for key, value in attrs})
        self.open[-1].children.append(node)
        if tag not in _VOID_TAGS:
            self.open.append(node)

    def handle_startendtag(
        self, tag: str, attrs: List[Tuple[str, Optional[str]]]
    ) -> None:
        self.open[-1].children.append(Node(tag, {k: v or "" for k, v in attrs}))

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.open) - 1, 0, -1):
            if self.open[i].tag == tag:
                del self.open[i:]
                return

    def handle_data(self, data: str) -> None:
        if self.open[-1].tag not in ("script", "style"):
            self.open[-1].children.append(data)


@dataclass
class CedarCollege:
    url: str
    name: str
    city: str = ""
    state: str = ""
    website: str = ""
    address: str = ""
    has_details: bool = False
    accessibility_info: Dict[str, Any] = field(default_factory=dict)


def _field(node: Node, name: str) -> Optional[Node]:
    # CeDaR joins some names with "-" and others with "__"
    return node.find(css=f"field--name-field-{name}") or node.find(
        css=f"field--name-field__{name}"
    )


def _value(node: Node, name: str) -> str:
    """A field's text, without its label."""
    found = _field(node, name)
    if not found:
        return ""
    item = found.find(css="field__item") or found
    return item.text().strip(" ,")


def _link(node: Node, name: str) -> str:
    found = _field(node, name)
    anchor = found.find("a") if found else None
    href = anchor.attrs.get("href", "").strip() if anchor else ""
    return href if href.startswith(("http://", "https://")) else ""


def _items(node: Node, name: str) -> List[str]:
    found = _field(node, name)
    return [item.text() for item in found.find_all("li")] if found else []


def _tables(node: Node) -> Dict[str, List[Tuple[str, str]]]:
    """The rating tables: {caption: [(what, level of service), ...]}."""
    tables: Dict[str, List[Tuple[str, str]]] = {}
    for table in node.find_all("table"):
        caption = table.find("caption")
        rows = tables.setdefault(caption.text() if caption else "", [])
        for row in table.find_all("tr"):
            label, level = row.find(css="leftTable"), row.find(css="iconLegend")
            if label and level:
                rows.append((label.text(), level.text()))
    return tables


def _accommodations(tables: Dict[str, List[Tuple[str, str]]]) -> List[str]:
    """Those a college has provided. "Not provided" is left out, because CeDaR says
    it only means that nobody needed it lately, not that it would be refused."""
    provided = []
    for caption in _ACCOMMODATION_TABLES:
        for label, level in tables.get(caption, []):
            label = label.replace("accomodations", "accommodations")
            if level == "Commonly provided":
                provided.append(label)
            elif level == "Provided occasionally":
                provided.append(f"{label} (provided occasionally)")
    return provided


def _access_notes(tables: Dict[str, List[Tuple[str, str]]]) -> str:
    levels: Dict[str, List[str]] = {}
    for label, level in tables.get(_ACCESS_TABLE, []):
        if level != "Not applicable":
            levels.setdefault(level, []).append(label)
    return " ".join(f"{k}: {'; '.join(v)}." for k, v in levels.items())


def _accessibility_info(node: Node) -> Dict[str, Any]:
    tables = _tables(node)
    courses = " ".join(_items(node, "courses-or-degree-programs")).lower()
    raw_programs = [
        item
        for item in _items(node, "disability-related-program")
        if not item.lower().startswith("no additional specialized programs")
    ]
    programs_text = " ".join(raw_programs).lower()
    raw_services = [
        item
        for item in _items(node, "disability-related-service")
        if not item.lower().startswith("no ")
    ]
    services_text = " ".join(raw_services).lower()
    info = {
        "dso_phone": _value(node, "disability-office-phone"),
        "dso_email": _value(node, "disability-office-email-ad"),
        "dso_url": _link(node, "disability-office-website"),
        "accommodations_provided": _accommodations(tables),
        "campus_accessibility_notes": _access_notes(tables),
        "counseling_services": "; ".join(_items(node, "types-of-counseling-and-p")),
        "specialized_programs": raw_programs,
        "disability_services": raw_services,
        "has_asl_program": "american sign language" in courses,
        "has_disability_studies_program": "disability studies" in courses,
        "has_deaf_studies_program": "deaf studies" in courses,
        "has_braille_courses": "braille" in courses,
        "has_autism_program": "autism" in programs_text,
        "has_deaf_hoh_program": "deaf" in programs_text,
        "has_intellectual_disability_program": "intellectual disabilit"
        in programs_text,
        "has_ld_adhd_program": "learning disabilit" in programs_text
        or "adhd" in programs_text,
        "has_disability_coaching": "coaching" in services_text,
        "has_disability_tutoring": "tutoring" in services_text,
        "has_disability_testing": "testing to provide documentation" in services_text,
    }
    return {key: value for key, value in info.items() if value}


def _clean_url(url: str) -> str:
    return re.sub(r"[?#].*$", "", url).replace("/index.php/", "/", 1)


def _format_address(
    line1: str, line2: str, city: str, state: str, zip_code: str
) -> str:
    street = ", ".join(p for p in (line1, line2) if p)
    locality = ", ".join(p for p in (city, state) if p)
    tail = " ".join(p for p in (locality, zip_code) if p)
    return ", ".join(p for p in (street, tail) if p)


def parse_page(html: str) -> List[CedarCollege]:
    """Every college on a saved page. Other pages (About, FAQ...) give none."""
    builder = _TreeBuilder()
    builder.feed(html)
    root = builder.root
    canonical = next(
        (n.attrs["href"] for n in root.find_all("link") if _is_canonical(n)), ""
    )
    colleges = []
    for record in root.find_all("article", css="node--type-cedar-record"):
        title = record.find(css="node__title")
        anchor = title.find("a") if title else None
        url = anchor.attrs.get("href", "") if anchor else canonical
        name = title.text() if title else ""
        if not name:
            page_title = root.find("title")
            name = page_title.text().rsplit(" | ", 1)[0] if page_title else ""
        if "/institution/" not in url or not name:
            continue
        state = _value(record, "college-university-state")
        city = _value(record, "col-u-city")
        state_code = _STATES.get(state, state)
        address = _format_address(
            _value(record, "col-u-address-line-1"),
            _value(record, "col-u-address-line-2"),
            city,
            state_code,
            _value(record, "col-u-zip-code"),
        )
        info = _accessibility_info(record)
        colleges.append(
            CedarCollege(
                url=_clean_url(url),
                name=name,
                city=city,
                state=state_code,
                website=_link(record, "university-link"),
                address=address,
                has_details="accommodations_provided" in info,
                accessibility_info=info,
            )
        )
    return colleges


def _is_canonical(node: Node) -> bool:
    return node.attrs.get("rel") == "canonical" and "href" in node.attrs
