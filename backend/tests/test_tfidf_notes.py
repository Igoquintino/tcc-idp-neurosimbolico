import ast
import copy
import re
import sys
from pathlib import Path

import pytest
from app.pipeline.extractors import ExtractionResult, ExtractionStats
from app.pipeline.symbolic_filter import apply_symbolic_filter
from app.pipeline.tfidf_notes import (
    FooterNotesAnalysis,
    NoteCategorySuggestion,
    NoteCluster,
    analyze_footer_notes,
    cluster_footer_notes,
    compute_tfidf_vectors,
    cosine_similarity,
    suggest_note_categories,
    tokenize_note_text,
)
from app.schemas import BlockResult

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _make_minimal_profile() -> dict:
    return {
        "profile_id": "ensaio_notas_v1",
        "schema_version": "1.0",
        "domain": "Laboratório - Operações",
        "document_title": "Planilha de acompanhamento",
        "layout": {
            "multi_block": False,
            "row_mode": "dynamic",
            "expected_rows_per_block": None,
            "block_anchor_header": "ITEM_ID",
            "footer_anchors": ["OBS", "NOTAS"],
        },
        "columns": [
            {
                "canonical_name": "ITEM_ID",
                "aliases": ["ITEM"],
                "data_type": "integer",
                "extractor": "ppocr_onnx",
                "required": True,
            }
        ],
        "confidence_threshold": 0.85,
        "export_mode": "tabular_tidy",
    }


def test_tokenize_tfidf_and_cosine_similarity_math_t4_7() -> None:
    """T4.7: tokenização normalizada, vetores TF-IDF L2 normalizados e cosseno em [0, 1]."""
    tokens = tokenize_note_text("OBS: Falta de ração no turno da tarde!")
    assert "obs" in tokens
    assert "falta" in tokens
    assert "racao" in tokens
    assert "turno" in tokens
    assert "tarde" in tokens
    assert "de" not in tokens
    assert "no" not in tokens

    vectors = compute_tfidf_vectors(
        [
            "falta insumo turno tarde",
            "falta insumo turno tarde",
            "lampada queimada corredor",
            "   ",
        ]
    )
    assert len(vectors) == 4
    assert sum(w * w for w in vectors[0].values()) == pytest.approx(1.0)
    assert vectors[3] == {}

    assert cosine_similarity(vectors[0], vectors[1]) == pytest.approx(1.0)
    assert cosine_similarity(vectors[0], vectors[2]) == pytest.approx(0.0)
    assert cosine_similarity(vectors[0], vectors[3]) == 0.0
    assert cosine_similarity({}, {}) == 0.0


def test_cluster_footer_notes_groups_similar_and_preserves_input_inv01_inv02_t4_7() -> None:
    """T4.7 / INV-01, INV-02: agrupa notas semelhantes sem mutar footer_notes."""
    notes = {
        "OBS": "OBS: falta insumo turno tarde",
        "OBS_2": "OBS: turno tarde sem insumo disponivel",
        "OBS_3": "OBS: lampada queimada corredor norte",
    }
    snapshot = copy.deepcopy(notes)

    clusters = cluster_footer_notes(notes, similarity_threshold=0.30, top_k_terms=3)

    assert notes == snapshot
    assert len(clusters) == 2
    assert all(isinstance(c, NoteCluster) for c in clusters)
    assert clusters[0].cluster_id == 1
    assert clusters[0].representative_key == "OBS"
    assert clusters[0].member_keys == ["OBS", "OBS_2"]
    assert len(clusters[0].top_terms) <= 3
    assert set(clusters[0].top_terms) & {"insumo", "turno", "tarde"}

    assert clusters[1].cluster_id == 2
    assert clusters[1].member_keys == ["OBS_3"]

    assert cluster_footer_notes({}) == []


def test_suggest_note_categories_schema_driven_and_verbatim_inv01_inv02_inv04_t4_7() -> None:
    """T4.7 / INV-01, INV-02, INV-04: categorias vêm do chamador e raw_text fica verbatim."""
    notes = {
        "NOTAS": "NOTAS: atraso entrega caminhão lote 4",
        "NOTAS_2": "NOTAS: sensor termometro descalibrado bancada",
        "NOTAS_3": "NOTAS: observacao generica sem relacao",
    }
    prototypes = {
        "logistica": ["atraso entrega caminhao transporte lote"],
        "manutencao": ["sensor termometro descalibrado equipamento bancada"],
    }

    suggestions = suggest_note_categories(
        notes,
        prototypes,
        similarity_threshold=0.20,
    )
    assert len(suggestions) == 3
    assert all(isinstance(s, NoteCategorySuggestion) for s in suggestions)

    by_key = {s.note_key: s for s in suggestions}
    assert by_key["NOTAS"].suggested_category == "logistica"
    assert by_key["NOTAS"].raw_text == "NOTAS: atraso entrega caminhão lote 4"
    assert by_key["NOTAS"].similarity >= 0.20

    assert by_key["NOTAS_2"].suggested_category == "manutencao"
    assert by_key["NOTAS_2"].raw_text == "NOTAS: sensor termometro descalibrado bancada"

    assert by_key["NOTAS_3"].suggested_category is None
    assert by_key["NOTAS_3"].raw_text == "NOTAS: observacao generica sem relacao"

    analysis = analyze_footer_notes(
        notes,
        category_prototypes=prototypes,
        category_threshold=0.20,
    )
    assert isinstance(analysis, FooterNotesAnalysis)
    assert len(analysis.suggestions) == 3
    assert len(analysis.clusters) >= 1


def test_symbolic_filter_integrates_footer_notes_analysis_t4_7() -> None:
    """T4.7: apply_symbolic_filter popula footer_notes_analysis quando há rodapé e None quando vazio."""
    profile = _make_minimal_profile()

    extraction_with_notes = ExtractionResult(
        blocks=[BlockResult(block_index=1, bbox=(0, 0, 300, 200), rows=[])],
        footer_texts=[
            (10, "OBS: equipamento calibrado turno manha", 0.92),
            (11, "OBS: calibrado turno manha verificado", 0.90),
        ],
        stats=ExtractionStats(),
    )
    res = apply_symbolic_filter(extraction_with_notes, profile)
    assert res.footer_notes == {
        "OBS": "OBS: equipamento calibrado turno manha",
        "OBS_2": "OBS: calibrado turno manha verificado",
    }
    assert res.footer_notes_analysis is not None
    assert len(res.footer_notes_analysis.clusters) == 1
    assert res.footer_notes_analysis.clusters[0].member_keys == ["OBS", "OBS_2"]

    extraction_empty = ExtractionResult(
        blocks=[BlockResult(block_index=1, bbox=(0, 0, 300, 200), rows=[])],
        footer_texts=[],
        stats=ExtractionStats(),
    )
    res_empty = apply_symbolic_filter(extraction_empty, profile)
    assert res_empty.footer_notes == {}
    assert res_empty.footer_notes_analysis is None


def test_tfidf_notes_zero_sklearn_scipy_network_or_domain_literals_inv04_05_08() -> None:
    """INV-04 / INV-05 / INV-08: pure stdlib sem sklearn/scipy/HTTP e sem literais de domínio."""
    src_path = BACKEND_DIR / "app" / "pipeline" / "tfidf_notes.py"
    source = src_path.read_text(encoding="utf-8")

    for forbidden_domain in (
        "GAIOLA",
        "N_AVES",
        "OVOS_INT",
        "OVOS_QUEB",
        "AVES_MORTAS",
        "data_coleta",
        "grupo",
        "Zootecnia",
    ):
        assert re.search(rf"\b{re.escape(forbidden_domain)}\b", source) is None

    tree = ast.parse(source)
    forbidden_modules = {"sklearn", "scipy", "requests", "httpx"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden_modules
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in forbidden_modules
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"eval", "exec"}

    assert "sklearn" not in sys.modules
    assert "scipy" not in sys.modules
