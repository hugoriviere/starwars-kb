from app.ingest.dates import parse_date, year_page
from app.ingest.wikitext import (
    bullets, continuity, find_template, link_targets, list_values, section_raw, split_params, to_text,
)


def test_dates_simple():
    d = parse_date("[[41 BBY]],<ref name=\"T\">''[[Star Wars: Timelines]]''</ref> Tatooine")
    assert (d.start, d.end, d.precision) == (-41, -41, "exact")
    assert parse_date("[[4 ABY]], Endor").start == 4
    assert parse_date("[[0 BBY/Legends|0 BBY]] ([[Great ReSynchronization|35:3:8]])").start == 0


def test_dates_approx_range():
    assert parse_date("c. [[19 BBY]]").precision == "approx"
    d = parse_date("[[22 BBY]]–[[19 BBY]]")
    assert (d.start, d.end, d.precision) == (-22, -19, "range")
    d = parse_date("Between 25,000 BBY and 1,000 BBY")
    assert (d.start, d.end) == (-25000, -1000)
    assert parse_date("before [[32 BBY]]").precision == "before"
    assert parse_date("") is None and parse_date("Unknown") is None
    assert parse_date("[[19 BBY]]").label == "19 BBY"


def test_year_page():
    assert year_page("19 BBY") == -19
    assert year_page("4 ABY/Legends") == 4
    assert year_page("Tatooine") is None


def test_continuity():
    assert continuity("Tatooine/Legends", []) == "legends"
    assert continuity("Mara Jade", ["leg"]) == "legends"
    assert continuity("Liam Neeson", ["rwp"]) == "real"
    assert continuity("Tatooine", []) == "canon"


def test_infobox_and_values():
    text = "{{Top}}\n{{Youmay|x}}\n{{CelestialBody\n|name=Tatooine\n|region=*[[Outer Rim Territories]]<ref name=\"a\">{{Databank|t}}</ref>\n**[[Galactic Frontier]]\n|coordinates=[[Standard Galactic Grid|R-16]]<ref name=\"b\" />\n}}\nBody"
    name, body = find_template(text, {"CelestialBody"})
    p = split_params(body)
    assert name == "CelestialBody"
    assert to_text(p["coordinates"]) == "R-16"
    assert link_targets(p["region"]) == ["Outer Rim Territories", "Galactic Frontier"]
    assert list_values(p["region"])[0] == "Outer Rim Territories"


def test_sections_and_bullets():
    raw = "intro\n==Events==\n*A [[X]] happens.\n**detail\n*B\n==Births==\n*[[Luke Skywalker]]\n"
    ev = bullets(section_raw(raw, "Events"))
    assert ev == ["A [[X]] happens. detail", "B"]
    assert link_targets(bullets(section_raw(raw, "Births"))[0]) == ["Luke Skywalker"]


def test_date_in_link_target():
    d = parse_date('By [[22 BBY/Legends|13:3:14]]<ref name="HNN" />')
    assert d.start == -22


def test_find_infobox_skips_banners():
    from app.ingest.pipeline import find_infobox

    text = "{{Top|leg}}\n{{Youmay|x}}\n{{MultipleIssues|image}}\n{{Character\n|name=Mara Jade\n|birth=[[17 BBY/Legends|17 BBY]]\n}}\nMara..."
    name, params = find_infobox(text)
    assert name == "Character" and "birth" in params


def test_chunk_sections_size():
    from app.ingest.pipeline import PASSAGE_CHARS, chunk_sections

    long_para = "Sentence number one is here. " * 200
    chunks = chunk_sections([("Intro", "short para\n" + long_para)])
    assert len(chunks) > 1
    assert all(len(t) <= PASSAGE_CHARS * 1.2 for _, t in chunks)


def test_date_number_not_split():
    d = parse_date("Sometime between 1032 BBY and 22 BBY")
    assert (d.start, d.end) == (-1032, -22)
    assert parse_date("[[1032 BBY]]").start == -1032
    d = parse_date("Several hundred years before the crisis of 24 BBY–22 BBY")
    assert d.precision == "before"
