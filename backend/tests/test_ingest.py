"""
Tests for reading headings and sections from an EPUB page
"""

from bs4 import BeautifulSoup
from ingest import extract_blocks, link_sections

# The same shape as the 1040 Instructions: "Part IV" only looks like a heading
PAGE = """
<h2>Schedule 1-A</h2>
<div class="subsect-head">Part III No Tax on Overtime</div>
<h4>Line 18.</h4> <div>Overtime text.</div>
<div class="subsect-head">Part IV No Tax on Car Loan Interest</div>
<div>You may be able to deduct interest.</div>
<h4>Applicable passenger vehicle.</h4> <div>A used vehicle does not qualify.</div>
"""


def headings(html):
    blocks = extract_blocks(BeautifulSoup(html, "html.parser"), "page.xhtml", {}, set())
    return {b.text: b.parents for b in blocks if b.kind == "heading"}


def test_title_styled_as_a_heading_counts_as_one():
    found = headings(PAGE)
    assert found["Applicable passenger vehicle."] == ["Part IV No Tax on Car Loan Interest"]


def test_new_section_ends_the_one_before():
    found = headings(PAGE)
    assert found["Line 18."] == ["Part III No Tax on Overtime"]
    assert found["Part IV No Tax on Car Loan Interest"] == []


def test_long_styled_text_is_not_a_heading():
    assert headings(f'<div class="subsect-head">{"word " * 50}</div>') == {}


def link(paths, limit=15):
    metadatas = [{"pub_id": "p1", "section": "page.xhtml", "section_title": "", "section_rest": ""}
                 for _ in paths]
    link_sections([f"p1-{i:04d}" for i in range(len(paths))], metadatas, paths, limit)
    return metadatas


def test_opening_of_a_section_lists_the_rest():
    opening, _, _, other = link([("Part IV Car Loans",), ("Part IV Car Loans", "Limit"),
                                 ("Part IV Car Loans", "Vehicles"), ("Part V Seniors",)])
    assert opening["section_rest"] == "p1-0001,p1-0002"
    assert opening["section_title"] == "Car Loans"      # without "Part IV"
    assert other["section_rest"] == ""


def test_long_section_is_left_alone():
    paths = [("Big",)] + [("Big", f"Part {i}") for i in range(4)]
    assert link(paths, limit=4)[0]["section_rest"] != ""
    assert link(paths, limit=3)[0]["section_rest"] == ""
