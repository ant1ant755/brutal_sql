"""Sentence templates: how each join type is phrased in words.

These are **starting templates**. The sentences only need to embed close to
how people ask, so they are not polished English. All wording lives in this
module, so it can be tuned without touching the sentence generator.

How to change the wording:

* Edit the format string of a join type in ``EDGE_TEMPLATES``, or the
  one-table ``TABLE_TEMPLATE``. Keep the placeholders ``{parent}``, ``{verb}``
  and ``{child}`` (``TABLE_TEMPLATE`` uses ``{parent}`` only).
* Every ``JoinType`` must keep a template; a test checks this.
* Changing the wording also changes the exact-sentence tests in
  ``test_templates.py``. Get the user's approval before editing them
  (CLAUDE.md testing rules).

Inputs are used exactly as given. Callers pass the table's readable name (a
mirror table's role name, e.g. ``managers``) and the verb exactly as written
in the annotations file: ``verb_forward`` when walking from the foreign key
table to the referenced table, ``verb_backward`` the other way. There is no
tense conversion here: write verbs in the past tense in the annotations file
("placed", "placed by").

Examples (parent ``customer``, verb ``placed``, child ``orders``):

=========  ===================================  ======================================
Join type  Template                             Example
=========  ===================================  ======================================
INNER      ``{parent} {verb} {child}``          customer placed orders
LEFT       ``{parent}, with {child} {verb}      customer, with orders placed if any
           if any``
ANTI       ``{parent} not {verb} {child}``      customer not placed orders
SEMI       ``{parent} who {verb} {child}``      customer who placed orders
One table  ``{parent}``                         customer
=========  ===================================  ======================================
"""

from collections.abc import Mapping
from types import MappingProxyType

from brutal_sql.graph.join_tree import JoinType

EDGE_TEMPLATES: Mapping[JoinType, str] = MappingProxyType(
    {
        JoinType.INNER: "{parent} {verb} {child}",
        JoinType.LEFT: "{parent}, with {child} {verb} if any",
        JoinType.ANTI: "{parent} not {verb} {child}",
        JoinType.SEMI: "{parent} who {verb} {child}",
    }
)
"""Format string per join type, with ``{parent}``, ``{verb}`` and ``{child}``."""

TABLE_TEMPLATE = "{parent}"
"""Format string for a tree of one table, with ``{parent}`` only."""


class SentenceTemplateError(ValueError):
    """Raised when a phrase cannot be built from the given join type or words."""


def phrase_edge(join_type: JoinType | str, parent: str, verb: str, child: str) -> str:
    """Return the phrase for one join from parent to child.

    join_type is a JoinType or its value (e.g. "anti"). Words are used as
    given, e.g. phrase_edge(JoinType.ANTI, "customer", "placed", "orders")
    returns "customer not placed orders". Raises SentenceTemplateError for an
    unknown join type or blank words.
    """
    template = EDGE_TEMPLATES[_to_join_type(join_type)]
    _require_words(parent=parent, verb=verb, child=child)
    return template.format(parent=parent, verb=verb, child=child)


def phrase_table(table: str) -> str:
    """Return the phrase for a tree of one table, e.g. "customer".

    Raises SentenceTemplateError when table is not a non-blank string.
    """
    _require_words(table=table)
    return TABLE_TEMPLATE.format(parent=table)


def _to_join_type(join_type: object) -> JoinType:
    """Return join_type as a JoinType, or raise SentenceTemplateError."""
    if not isinstance(join_type, str):
        raise SentenceTemplateError(f"unknown join type: {join_type!r}")
    try:
        return JoinType(join_type)
    except ValueError as error:
        raise SentenceTemplateError(f"unknown join type: {join_type!r}") from error


def _require_words(**words: object) -> None:
    """Raise SentenceTemplateError unless every word is a non-blank string."""
    for name, value in words.items():
        if not isinstance(value, str) or not value.strip():
            raise SentenceTemplateError(
                f"{name} must be a non-blank string, got {value!r}"
            )
