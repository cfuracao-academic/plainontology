"""Serve a PlainOntology file to AI agents over the Model Context Protocol.

Tools: list_concepts, describe_concept, search, validate_record, drift, and,
only with --allow-proposals, propose. The file is re-read on every call, so a
person's edits are seen at once. Agents never overwrite lines: proposals are
written as ``[proposed]`` lines for a person to accept (remove the tag) or delete.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from . import __version__
from .api import compare
from .check import validate_record as _validate
from .model import CHILD_KINDS, RULE_KINDS, Concept, Ontology, Tag
from .textformat import NAME, dump_concept, load, parse_statement, save

INSTRUCTIONS = (
    "This server exposes the ontology (concepts, properties, relations) and semantic layer "
    "(labels, definitions, synonyms, mappings) of a system as a plain text file. "
    "Use list_concepts and search to find the right concept, describe_concept before writing "
    "structured data, and validate_record to check a record you produced against the ontology."
)


# Every tool except propose only reads; the file is re-read on each call.
READS_FILE = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
READS_SOURCES = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)
WRITES_PROPOSAL = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)

ConceptName = Annotated[
    str,
    Field(
        description=(
            "Exact concept name as listed by list_concepts, for example 'Book' (case is ignored). Labels and "
            "synonyms are not accepted here; use search to find the name from one of those."
        )
    ),
]
SearchQuery = Annotated[
    str,
    Field(
        description=(
            "One or more words, for example 'checkout' or 'personal data'. Case is ignored; each word is matched "
            "as a substring."
        )
    ),
]
JsonRecord = Annotated[
    dict[str, Any],
    Field(description=("The JSON object to check, for example structured output you are about to act on.")),
]
ProposalTarget = Annotated[
    str,
    Field(
        description=(
            "Concept name, or 'Concept.property' to propose a line under a property. A new concept name creates a "
            "[proposed] concept."
        )
    ),
]
ProposalLine = Annotated[
    str,
    Field(
        description=(
            "One line of the file format without its indentation, for example 'synonym \"Checkout\"' or "
            "'has isbn : text unique'."
        )
    ),
]
ProposalReason = Annotated[str, Field(description="Short note on why, stored in the [proposed] tag.")]


def _incoming(onto: Ontology, name: str) -> list[str]:
    return [f"{c.name}.{s.name} -> {name}" for c in onto.concepts.values() for s in c.all("rel") if s.target == name]


def describe(onto: Ontology, concept: Concept) -> str:
    lines = dump_concept(concept)
    inherited = [s for s in onto.all_properties(concept) if s not in concept.properties()]
    if inherited:
        lines += ["", "Inherited:"] + [f"  {s.body()}" for s in inherited]
    if incoming := _incoming(onto, concept.name):
        lines += ["", "Used by:"] + [f"  {x}" for x in incoming]
    return "\n".join(lines)


def search_text(onto: Ontology, query: str, limit: int = 10) -> list[str]:
    terms = [t for t in re.split(r"\W+", query.lower()) if t]
    if not terms:
        return []
    scored = []
    for c in onto.concepts.values():
        fields = [(c.name, 3)]
        fields += [(s.value, 2) for s in c.all("label", "synonym")]
        fields += [(s.value, 1) for s in c.all("definition", "note")]
        fields += [(f"{s.name} {s.value}", 1) for s in c.properties()]
        score, hits = 0, []
        for text, weight in fields:
            low = text.lower()
            matched = [t for t in terms if t in low]
            if matched:
                score += weight * len(matched)
                hits.append(text)
        if score:
            definition = c.definition()
            scored.append((score, f"{c.name}" + (f": {definition}" if definition else "") + f"  (matched: {hits[0]})"))
    scored.sort(key=lambda x: -x[0])
    return [text for _, text in scored[:limit]]


def build_server(path: Path, allow_proposals: bool = False) -> MCPServer:
    from .extract import within_root

    path = within_root(Path(path))  # with PLAINONTO_SOURCE_ROOT set, the file must be inside it
    server = MCPServer(name="plainontology", version=__version__, instructions=INSTRUCTIONS)

    @server.tool(title="List concepts", annotations=READS_FILE)
    def list_concepts() -> str:
        """List every concept in the ontology, one per line as 'Name: definition'
        (just the name when it has no definition), in file order. Start here to
        learn the vocabulary; use search when you only know a word or synonym,
        and describe_concept for one concept's full detail. Read-only."""
        onto = load(path)
        if not onto.concepts:
            return "The ontology has no concepts yet."
        return "\n".join(c.name + (f": {c.definition()}" if c.definition() else "") for c in onto.concepts.values())

    @server.tool(title="Describe a concept", annotations=READS_FILE)
    def describe_concept(name: ConceptName) -> str:
        """Show one concept in full: its lines as written in the file (properties
        with types and rules, relations, labels, definition, synonyms, mappings),
        then the properties it inherits through is_a (all levels), then the
        relations in other concepts that point to it. Call it before writing data
        for that concept. If no concept has that name, the reply says so and
        suggests up to 3 close matches. Read-only."""
        onto = load(path)
        concept = onto.find(name)
        if concept is None:
            near = search_text(onto, name, 3)
            return f"No concept named '{name}'." + (" Closest: " + "; ".join(near) if near else "")
        return describe(onto, concept)

    @server.tool(title="Search concepts", annotations=READS_FILE)
    def search(query: SearchQuery) -> str:
        """Find concepts by keyword when you do not know the exact name. Each word
        of the query is matched, ignoring case, as a substring of a concept's name,
        labels and synonyms, definition and notes, and property names and
        descriptions; a concept matches if any word does. Matches on the name
        count most, then labels and synonyms, then the rest. Returns up to 10
        concepts, best first, one per line as 'Name: definition (matched: text)',
        or a line saying nothing matched. Keyword matching only, not semantic.
        Read-only."""
        hits = search_text(load(path), query)
        return "\n".join(hits) if hits else f"Nothing matches '{query}'."

    @server.tool(title="Validate a record", annotations=READS_FILE)
    def validate_record(concept: ConceptName, record: JsonRecord) -> dict[str, Any]:
        """Check a JSON object against a concept before acting on it: unknown
        fields, missing required fields, wrong types, enum values, rules (min,
        max, length, pattern, format) and nested objects. Returns
        {"ok": true/false, "issues": [...]} with one plain-language issue per
        problem; an unknown concept is reported as an issue. Lines still tagged
        [proposed] do not count. Read-only."""
        issues = _validate(load(path), concept, record)
        return {"ok": not issues, "issues": issues}

    @server.tool(title="Check drift from the sources", annotations=READS_SOURCES)
    def drift() -> str:
        """Re-read the file's sources now (schema files, or live databases
        read-only) and report how they differ from the file: concepts and
        properties added, removed or changed, or '0 change(s)' when they agree.
        Nothing is written. Applying the changes is deliberately left to a
        person, who runs `plainonto refresh` and reviews the result, so an agent
        never rewrites the file. Use it to tell whether the ontology still
        matches the system before relying on it."""
        _, _, report = compare(path)
        return report.render()

    if allow_proposals:

        @server.tool(title="Propose a line", annotations=WRITES_PROPOSAL)
        def propose(concept: ProposalTarget, line: ProposalLine, reason: ProposalReason = "agent") -> str:
            """Propose one line for a concept, for example 'synonym "Loan"' or
            'has isbn : text unique'. Use 'Concept.property' as the concept to
            propose a line under a property, such as 'pattern "^[0-9]{13}$"'.
            It is written with a [proposed] tag for a person to review; nothing
            existing is changed."""
            if any(unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in line):
                return "Not added: the line contains a line break or control character."
            try:
                statement = parse_statement(line)
            except ValueError as exc:
                return f"Not added: {exc}"
            if statement.kind == "comment":
                return "Not added: comments cannot be proposed."
            onto = load(path)
            concept_name, prop_name = onto.split_target(concept)
            if not re.fullmatch(NAME, concept_name) or (prop_name and not re.fullmatch(NAME, prop_name)):
                return f"Not added: '{concept}' is not a valid concept name (or Concept.property)."
            detail = " ".join(
                "".join(" " if ch in "[]" or unicodedata.category(ch)[0] == "C" else ch for ch in reason).split()
            )
            statement.tag, statement.raw = Tag("proposed", detail[:80]), ""
            target = onto.find(concept_name)
            if prop_name:
                prop = target.prop(prop_name) if target is not None else None
                if prop is None:
                    return f"Not added: {concept} is not a property in the file."
                if statement.kind not in CHILD_KINDS:
                    return f"Not added: '{statement.kind}' cannot go under a property."
                lines = prop.children
            else:
                if statement.kind in RULE_KINDS:
                    return f"Not added: '{statement.kind}' rules go under a property; use concept 'Concept.property'."
                if target is None:
                    target = Concept(concept_name, Tag("proposed", detail[:80]))
                    onto.concepts[concept_name] = target
                lines = target.statements
            existing = next((s for s in lines if s.key() == statement.key()), None)
            if existing is not None and existing.body() == statement.body():
                return f"Already present: {existing.render()}"
            if existing is not None:
                return (
                    f"Not added: {concept} already has '{existing.render()}'. A proposal cannot replace an "
                    "existing line; propose a note instead, or ask a person to change it."
                )
            lines.append(statement)
            try:
                save(path, onto)
            except ValueError as exc:
                return f"Not added: {exc}"
            return f"Proposed for {concept}: {statement.render()}"

    @server.resource(
        "ontology://file", name="ontology", mime_type="text/plain", description="The whole ontology file as plain text."
    )
    def ontology_file() -> str:
        return path.read_text(encoding="utf-8-sig")

    return server
