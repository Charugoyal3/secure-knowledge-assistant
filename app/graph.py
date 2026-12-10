"""LangGraph flow: route -> retrieve -> relevance -> ground -> verify -> (rewrite once) -> abstain."""

from __future__ import annotations

import re
from typing import Any, Literal, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph

from app.ingest import clean_text
from app.retrieval import Repository, content_terms

ABSTAIN: dict[str, Any] = {"answer": "I don't know", "citations": []}
MAX_QUESTION_CHARS = 1000
RETRIEVE_LIMIT = 8
MAX_PASSAGES = 4
MAX_SPANS = 3
MIN_LEXICAL = 0.5
MIN_DENSE = 0.6
CITATION_FIELDS = ("doc_id", "title", "version", "date", "chapter", "section", "section_id")


class Reasoner(Protocol):
    def select_evidence(self, question: str, passages: list[str]) -> list[dict]: ...

    def rewrite(self, question: str) -> str: ...


class State(TypedDict, total=False):
    team: str
    question: str
    query: str
    rewrites: int
    candidates: list[dict]
    passages: list[dict]
    spans: list[dict]
    answer: str
    citations: list[dict]


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _fold(text: str) -> str:
    """Whitespace-squashed text without Markdown emphasis marks, so a quote that drops `**` still
    matches its passage. Only formatting characters are ignored; the words must be identical."""
    return _squash(re.sub(r"[*_`]+", "", text))


class KnowledgeGraph:
    def __init__(self, repository: Repository, reasoner: Reasoner) -> None:
        self.repository = repository
        self.reasoner = reasoner
        self.graph = self._build()

    def ask(self, team: str, question: str) -> dict[str, Any]:
        final = self.graph.invoke({"team": team, "question": question})
        if final.get("citations") and final.get("answer"):
            return {"answer": final["answer"], "citations": final["citations"]}
        return dict(ABSTAIN, citations=[])

    # --- nodes ---------------------------------------------------------------------------
    def _route(self, state: State) -> State:
        question = state["question"].strip()
        return {"query": question, "rewrites": 0, "spans": [], "passages": []}

    def _after_route(self, state: State) -> Literal["retrieve", "abstain"]:
        question = state["query"]
        if not content_terms(question) or len(question) > MAX_QUESTION_CHARS:
            return "abstain"
        return "retrieve"

    def _retrieve(self, state: State) -> State:
        found = self.repository.search(state["team"], state["query"], RETRIEVE_LIMIT)
        return {"candidates": found}

    def _relevance(self, state: State) -> State:
        relevant = [
            c
            for c in state["candidates"]
            if c["lexical"] >= MIN_LEXICAL or c["dense"] >= MIN_DENSE
        ]
        return {"passages": relevant[:MAX_PASSAGES]}

    def _after_relevance(self, state: State) -> Literal["ground", "rewrite", "abstain"]:
        if state["passages"]:
            return "ground"
        return "rewrite" if state["rewrites"] < 1 else "abstain"

    def _ground(self, state: State) -> State:
        texts = [f"{p['title']} / {p['section']}\n{clean_text(p['text'])}" for p in state["passages"]]
        return {"spans": self.reasoner.select_evidence(state["question"], texts)}

    def _verify(self, state: State) -> State:
        """Keep only quotes that appear verbatim in a retrieved passage."""
        kept: list[dict] = []
        seen: set[tuple[int, str]] = set()
        for span in state["spans"]:
            index, quote = span.get("passage"), span.get("quote")
            if not isinstance(index, int) or not isinstance(quote, str):
                continue
            if not 1 <= index <= len(state["passages"]):
                continue
            passage = state["passages"][index - 1]
            quote = _fold(clean_text(quote))
            if not quote or (index, quote) in seen:
                continue
            if quote not in _fold(clean_text(passage["text"])):
                continue
            seen.add((index, quote))
            kept.append({"passage": index, "quote": quote})
            if len(kept) == MAX_SPANS:
                break
        return {"spans": kept}

    def _after_verify(self, state: State) -> Literal["answer", "rewrite", "abstain"]:
        if state["spans"]:
            return "answer"
        return "rewrite" if state["rewrites"] < 1 else "abstain"

    def _rewrite(self, state: State) -> State:
        query = _squash(self.reasoner.rewrite(state["question"]))
        if not query or query.lower() == state["query"].lower():
            query = " ".join(content_terms(state["question"]))
        return {"query": query, "rewrites": state["rewrites"] + 1}

    def _answer(self, state: State) -> State:
        citations: list[dict] = []
        for span in state["spans"]:
            passage = state["passages"][span["passage"] - 1]
            citation = {key: passage[key] for key in CITATION_FIELDS}
            if citation not in citations:
                citations.append(citation)
        return {
            "answer": " ".join(span["quote"] for span in state["spans"]),
            "citations": citations,
        }

    def _abstain(self, state: State) -> State:
        return {"answer": ABSTAIN["answer"], "citations": []}

    def _build(self):
        graph = StateGraph(State)
        graph.add_node("route", self._route)
        graph.add_node("retrieve", self._retrieve)
        graph.add_node("relevance", self._relevance)
        graph.add_node("ground", self._ground)
        graph.add_node("verify", self._verify)
        graph.add_node("rewrite", self._rewrite)
        graph.add_node("answer", self._answer)
        graph.add_node("abstain", self._abstain)
        graph.add_edge(START, "route")
        graph.add_conditional_edges("route", self._after_route, ["retrieve", "abstain"])
        graph.add_edge("retrieve", "relevance")
        graph.add_conditional_edges("relevance", self._after_relevance, ["ground", "rewrite", "abstain"])
        graph.add_edge("ground", "verify")
        graph.add_conditional_edges("verify", self._after_verify, ["answer", "rewrite", "abstain"])
        graph.add_edge("rewrite", "retrieve")
        graph.add_edge("answer", END)
        graph.add_edge("abstain", END)
        return graph.compile()
