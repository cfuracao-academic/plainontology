"""SHACL export (validated with a real SHACL engine), LinkML extras and language tags."""

import pyshacl
import rdflib
import yaml
from rdflib.namespace import OWL, SKOS

from plainontology.check import check
from plainontology.export import to_linkml, to_shacl, to_turtle
from plainontology.textformat import dumps, loads

BASE = "https://example.org/lib#"
ONTO = loads(f"""\
prefix : <{BASE}>

concept Work
  label "Work"
  label "Œuvre"@fr

concept Lendable

concept Book
  is_a Work
  is_a Lendable
  synonym "Livre"@fr
  has isbn : text required unique
    label "ISBN"
    length 13..13
  has pages : integer
    min 1
  has status : enum(open|lost)
  has email : text
    format email
  author -> Person required
  unique (pages, status)

concept Person
  has name : text required
""")


def test_shacl_shapes_validate_data():
    shapes = rdflib.Graph().parse(data=to_shacl(ONTO), format="turtle")
    good = f"""
    @prefix : <{BASE}> . @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
    :b1 a :Book ; <{BASE}Book/isbn> "9780441013593" ; <{BASE}Book/pages> 412 ;
        <{BASE}Book/status> "open" ; <{BASE}Book/email> "a@example.org" ; <{BASE}Book/author> :p1 .
    :p1 a :Person ; <{BASE}Person/name> "Frank" .
    """
    conforms, _, _ = pyshacl.validate(rdflib.Graph().parse(data=good, format="turtle"), shacl_graph=shapes)
    assert conforms
    bad = f"""
    @prefix : <{BASE}> .
    :b2 a :Book ; <{BASE}Book/isbn> "123" ; <{BASE}Book/pages> 0 ; <{BASE}Book/status> "stolen" ;
        <{BASE}Book/email> "nope" .
    """
    conforms, _, text = pyshacl.validate(rdflib.Graph().parse(data=bad, format="turtle"), shacl_graph=shapes)
    assert not conforms
    for problem in (
        "MinLengthConstraint",
        "MinInclusiveConstraint",
        "InConstraint",
        "PatternConstraint",
        "MinCountConstraint",
    ):
        assert problem in text


def test_turtle_language_tags_and_keys():
    g = rdflib.Graph().parse(data=to_turtle(ONTO), format="turtle")
    work, book = rdflib.URIRef(BASE + "Work"), rdflib.URIRef(BASE + "Book")
    assert (work, SKOS.prefLabel, rdflib.Literal("Œuvre", lang="fr")) in g
    assert (book, SKOS.altLabel, rdflib.Literal("Livre", lang="fr")) in g
    assert (rdflib.URIRef(BASE + "Book/isbn"), SKOS.prefLabel, rdflib.Literal("ISBN")) in g
    assert len(list(g.objects(book, OWL.hasKey))) == 1  # unique (pages, status)


def test_linkml_mixins_unique_keys_and_rules():
    doc = yaml.safe_load(to_linkml(ONTO, "lib"))
    book = doc["classes"]["Book"]
    assert book["is_a"] == "Work" and book["mixins"] == ["Lendable"]
    assert doc["classes"]["Lendable"]["mixin"] is True
    assert set(book["unique_keys"]) == {"isbn_key", "pages_status_key"}
    assert book["attributes"]["pages"]["minimum_value"] == 1
    assert book["attributes"]["isbn"]["pattern"] == "^.{13,13}$" and book["attributes"]["isbn"]["title"] == "ISBN"
    assert book["structured_aliases"] == [{"literal_form": "Livre", "in_language": "fr"}]
    assert doc["classes"]["Work"]["annotations"] == {"label_fr": "Œuvre"}


def test_linkml_language_and_length_annotations():
    """Issues #1 and #2: the schema states its language; length bounds survive next to the pattern."""
    doc = yaml.safe_load(to_linkml(ONTO, "lib"))
    assert doc["in_language"] == "en"
    isbn = doc["classes"]["Book"]["attributes"]["isbn"]
    assert isbn["annotations"] == {"min_length": 13, "max_length": 13}
    only_max = yaml.safe_load(to_linkml(loads("concept A\n  has code : text\n    length ..8\n"), "a"))
    assert only_max["classes"]["A"]["attributes"]["code"]["annotations"] == {"max_length": 8}


LIBRARY = """\
concept Work
concept Lendable{mixin}
concept Book
  is_a Work
  is_a Lendable
concept Ebook
  is_a Lendable
  is_a Work
"""


def test_linkml_inferred_mixin_flips_without_a_mixin_line():
    """The 0.2 rule (kept for files without mixin lines): Ebook's first parent turns Lendable into a class."""
    doc = yaml.safe_load(to_linkml(loads(LIBRARY.format(mixin="")), "lib"))
    assert "mixin" not in doc["classes"]["Lendable"]
    assert "mixins" not in doc["classes"]["Book"] and doc["classes"]["Book"]["comments"] == ["also a kind of Lendable"]
    hint = check(loads("concept Work\nconcept Lendable\nconcept Book\n  is_a Work\n  is_a Lendable\n"))
    assert [(i.level, i.concept) for i in hint] == [("info", "Lendable")] and "'mixin' line" in hint[0].message


def test_linkml_explicit_mixin_is_stable():
    """Issue #3: with a mixin line the export follows the file, whatever order the parents come in."""
    onto = loads(LIBRARY.format(mixin="\n  mixin"))
    doc = yaml.safe_load(to_linkml(onto, "lib"))
    assert doc["classes"]["Lendable"]["mixin"] is True
    for name in ("Book", "Ebook"):
        assert doc["classes"][name]["is_a"] == "Work" and doc["classes"][name]["mixins"] == ["Lendable"]
    assert check(onto) == []
    # A mixin with a plain parent: LinkML's is_a joins only two mixins, so the plain parent is a comment.
    mixed = yaml.safe_load(to_linkml(loads("concept Thing\nconcept Tagged\n  mixin\n  is_a Thing\n"), "m"))
    tagged = mixed["classes"]["Tagged"]
    assert "is_a" not in tagged and tagged["comments"] == ["also a kind of Thing"]


def test_mixin_line_round_trips_and_proposals_do_not_count():
    text = "concept Lendable\n  mixin\n\nconcept Draft\n  mixin [proposed: agent]\n"
    onto = loads(text)
    assert dumps(onto).endswith(text) and [s.kind for s in onto.concepts["Lendable"].statements] == ["mixin"]
    doc = yaml.safe_load(to_linkml(onto, "x"))
    assert doc["classes"]["Lendable"]["mixin"] is True and "mixin" not in doc["classes"]["Draft"]
