"""TF-IDF e similaridade de cosseno em Python puro para análise de notas de rodapé (Task T4.7).

Opera 100% localmente sobre a biblioteca padrão (sem `scikit-learn` ou `scipy`,
respeitando o orçamento de RAM < 512 MB — INV-08) e nunca altera nem corrige os
textos originais em `footer_notes` (INV-01, INV-02, INV-04, INV-05).
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, deque
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet

from pydantic import BaseModel, Field

_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")

DEFAULT_PT_STOPWORDS: frozenset[str] = frozenset(
    {
        "de",
        "da",
        "do",
        "das",
        "dos",
        "em",
        "no",
        "na",
        "nos",
        "nas",
        "um",
        "uma",
        "uns",
        "umas",
        "para",
        "por",
        "com",
        "que",
        "como",
        "mais",
        "foi",
        "sao",
        "ser",
        "esta",
        "este",
        "esse",
        "essa",
        "isso",
        "ao",
        "aos",
        "ou",
    }
)


class NoteCategorySuggestion(BaseModel):
    """Sugestão analítica somente-leitura para uma nota de rodapé (INV-01/02)."""

    note_key: str
    raw_text: str
    suggested_category: str | None = None
    similarity: float = Field(ge=0.0, le=1.0)


class NoteCluster(BaseModel):
    """Agrupamento determinístico de notas semanticamente semelhantes."""

    cluster_id: int = Field(ge=1)
    representative_key: str
    member_keys: list[str]
    top_terms: list[str] = Field(default_factory=list)


class FooterNotesAnalysis(BaseModel):
    """Resultado complementar da análise TF-IDF sobre `footer_notes`."""

    suggestions: list[NoteCategorySuggestion] = Field(default_factory=list)
    clusters: list[NoteCluster] = Field(default_factory=list)


def tokenize_note_text(
    text: str,
    *,
    stopwords: AbstractSet[str] | None = None,
) -> list[str]:
    """Normaliza acentos/caixa e extrai tokens alfanuméricos relevantes (`len >= 2`)."""
    if not text:
        return []
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_lower = "".join(
        ch for ch in decomposed if not unicodedata.combining(ch)
    ).lower()
    active_stopwords = DEFAULT_PT_STOPWORDS if stopwords is None else stopwords
    return [
        token
        for token in _TOKEN_RE.findall(ascii_lower)
        if token not in active_stopwords
    ]


def compute_tfidf_vectors(
    documents: Sequence[str],
    *,
    stopwords: AbstractSet[str] | None = None,
) -> list[dict[str, float]]:
    """Calcula vetores esparsos TF-IDF suavizados e normalizados por norma L2."""
    n_docs = len(documents)
    if n_docs == 0:
        return []

    tokenized_docs = [
        tokenize_note_text(doc, stopwords=stopwords) for doc in documents
    ]
    doc_freq: Counter[str] = Counter()
    for tokens in tokenized_docs:
        doc_freq.update(set(tokens))

    idf: dict[str, float] = {
        term: math.log((1.0 + n_docs) / (1.0 + df)) + 1.0
        for term, df in doc_freq.items()
    }

    vectors: list[dict[str, float]] = []
    for tokens in tokenized_docs:
        if not tokens:
            vectors.append({})
            continue
        counts = Counter(tokens)
        total_tokens = float(len(tokens))
        raw_vec = {
            term: (count / total_tokens) * idf[term]
            for term, count in counts.items()
        }
        norm = math.sqrt(sum(weight * weight for weight in raw_vec.values()))
        if norm <= 0.0:
            vectors.append({})
        else:
            vectors.append({term: weight / norm for term, weight in raw_vec.items()})

    return vectors


def cosine_similarity(
    vec_a: Mapping[str, float],
    vec_b: Mapping[str, float],
) -> float:
    """Calcula similaridade de cosseno em `[0.0, 1.0]` entre vetores L2 normalizados."""
    if not vec_a or not vec_b:
        return 0.0
    smaller, larger = (vec_a, vec_b) if len(vec_a) <= len(vec_b) else (vec_b, vec_a)
    dot = sum(weight * larger[term] for term, weight in smaller.items() if term in larger)
    if not math.isfinite(dot):
        return 0.0
    return max(0.0, min(1.0, dot))


def cluster_footer_notes(
    footer_notes: Mapping[str, str],
    *,
    similarity_threshold: float = 0.35,
    top_k_terms: int = 3,
    stopwords: AbstractSet[str] | None = None,
) -> list[NoteCluster]:
    """Agrupa chaves de `footer_notes` por componentes conexos de similaridade >= limiar."""
    if not footer_notes:
        return []

    keys = list(footer_notes.keys())
    texts = [str(footer_notes[k]) for k in keys]
    vectors = compute_tfidf_vectors(texts, stopwords=stopwords)
    n = len(keys)

    adjacency: list[list[int]] = [[] for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if cosine_similarity(vectors[i], vectors[j]) >= similarity_threshold:
                adjacency[i].append(j)
                adjacency[j].append(i)

    visited = [False] * n
    clusters: list[NoteCluster] = []

    for start in range(n):
        if visited[start]:
            continue
        queue: deque[int] = deque([start])
        visited[start] = True
        members_idx: list[int] = []
        while queue:
            curr = queue.popleft()
            members_idx.append(curr)
            for neighbor in adjacency[curr]:
                if not visited[neighbor]:
                    visited[neighbor] = True
                    queue.append(neighbor)

        members_idx.sort()
        term_totals: Counter[str] = Counter()
        for idx in members_idx:
            for term, weight in vectors[idx].items():
                term_totals[term] += weight

        ranked_terms = sorted(
            term_totals.items(),
            key=lambda item: (-item[1], item[0]),
        )
        top_terms = [term for term, _ in ranked_terms[: max(0, top_k_terms)]]

        clusters.append(
            NoteCluster(
                cluster_id=len(clusters) + 1,
                representative_key=keys[members_idx[0]],
                member_keys=[keys[idx] for idx in members_idx],
                top_terms=top_terms,
            )
        )

    return clusters


def suggest_note_categories(
    footer_notes: Mapping[str, str],
    category_prototypes: Mapping[str, Sequence[str]],
    *,
    similarity_threshold: float = 0.25,
    stopwords: AbstractSet[str] | None = None,
) -> list[NoteCategorySuggestion]:
    """Sugere categorias para `footer_notes` a partir de protótipos fornecidos (INV-01/02/04)."""
    if not footer_notes:
        return []

    note_keys = list(footer_notes.keys())
    note_texts = [str(footer_notes[k]) for k in note_keys]
    cat_names = list(category_prototypes.keys())
    proto_texts = [
        " ".join(str(sample) for sample in category_prototypes[cat])
        for cat in cat_names
    ]

    all_vectors = compute_tfidf_vectors(
        [*note_texts, *proto_texts],
        stopwords=stopwords,
    )
    note_vecs = all_vectors[: len(note_keys)]
    proto_vecs = all_vectors[len(note_keys) :]

    suggestions: list[NoteCategorySuggestion] = []
    for note_key, raw_text, note_vec in zip(
        note_keys, note_texts, note_vecs, strict=True
    ):
        best_cat: str | None = None
        best_score = 0.0
        for cat_name, proto_vec in zip(cat_names, proto_vecs, strict=True):
            score = cosine_similarity(note_vec, proto_vec)
            if score > best_score:
                best_score = score
                best_cat = cat_name

        accepted_cat = best_cat if best_score >= similarity_threshold else None
        suggestions.append(
            NoteCategorySuggestion(
                note_key=note_key,
                raw_text=raw_text,
                suggested_category=accepted_cat,
                similarity=round(best_score, 6),
            )
        )

    return suggestions


def analyze_footer_notes(
    footer_notes: Mapping[str, str],
    *,
    category_prototypes: Mapping[str, Sequence[str]] | None = None,
    cluster_threshold: float = 0.35,
    category_threshold: float = 0.25,
) -> FooterNotesAnalysis:
    """Executa agrupamento TF-IDF e, se houver protótipos, sugestão de categorias."""
    clusters = cluster_footer_notes(
        footer_notes,
        similarity_threshold=cluster_threshold,
    )
    suggestions = (
        suggest_note_categories(
            footer_notes,
            category_prototypes,
            similarity_threshold=category_threshold,
        )
        if category_prototypes
        else []
    )
    return FooterNotesAnalysis(suggestions=suggestions, clusters=clusters)
