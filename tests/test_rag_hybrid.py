import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.test_rag_google_embeddings import FakeEmbeddingFunction


class OrthogonalKeywordEmbedding(FakeEmbeddingFunction):
    """Textos com 'oleo' em um eixo; 'receita' ou outros sem termos automotivos em eixo ortogonal."""

    def __call__(self, input):
        vecs = []
        for text in input:
            low = text.lower()
            if 'oleo' in low or 'fusivel' in low or 'tomada' in low:
                vecs.append([1.0, 0.0, 0.0])
            else:
                vecs.append([0.0, 1.0, 0.0])
        return vecs


class HybridRAGTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp, ignore_errors=True))
        self.manuals = self.tmp / 'manuals'
        self.manuals.mkdir()
        self.indice = self.tmp / 'indice'

    def test_hybrid_search_promotes_exact_keyword_match_via_rrf(self):
        from src.services.rag_service import RAGService

        (self.manuals / 'polo.pdf').write_bytes(b'%PDF-1.4\n%polo\n')
        pages = [
            SimpleNamespace(extract_text=lambda: 'Informacoes gerais sobre oleo e lubrificantes do motor. ' * 2),
            SimpleNamespace(extract_text=lambda: 'Especificacao de oleo VW 508 88 e capacidade do carter 4,3 litros. ' * 2),
            SimpleNamespace(extract_text=lambda: 'Troca de oleo recomendada na revisao anual da concessionaria. ' * 2),
        ]
        with patch('src.services.rag_service.PdfReader', return_value=SimpleNamespace(pages=pages)):
            rag = RAGService(
                manuals_dir=str(self.manuals),
                persist_dir=str(self.indice),
                embedding_function=OrthogonalKeywordEmbedding(),
            )
            hits = rag.search_manual_with_scores('capacidade carter oleo VW 508 88', top_k=2, mode='hibrida')

        self.assertEqual(len(hits), 2)
        self.assertEqual(hits[0]['page'], 2)  # BM25 + RRF puxa o match exato de VW 508 88 para #1

    def test_vehicle_subfolders_are_discovered_and_filtered(self):
        from src.services.rag_service import RAGService

        (self.manuals / 'polo').mkdir()
        (self.manuals / 'jeep').mkdir()
        (self.manuals / 'polo' / 'polo.pdf').write_bytes(b'%PDF-1.4\n%polo\n')
        (self.manuals / 'jeep' / 'jeep.pdf').write_bytes(b'%PDF-1.4\n%jeep\n')

        def reader_for(path):
            if 'jeep' in str(path):
                return SimpleNamespace(pages=[
                    SimpleNamespace(extract_text=lambda: 'Manual Jeep Renegade: pressao de oleo do motor e tracao 4x4. ' * 2)
                ])
            return SimpleNamespace(pages=[
                SimpleNamespace(extract_text=lambda: 'Manual VW Polo: pressao de oleo do motor e console 12V. ' * 2)
            ])

        with patch('src.services.rag_service.PdfReader', side_effect=reader_for):
            rag = RAGService(
                manuals_dir=str(self.manuals),
                persist_dir=str(self.indice),
                embedding_function=OrthogonalKeywordEmbedding(),
            )
            self.assertEqual(rag.list_vehicles(), ['jeep', 'polo'])
            jeep_hits = rag.search_manual_with_scores('pressao de oleo', top_k=3, vehicle='jeep')
            self.assertEqual([h['vehicle'] for h in jeep_hits], ['jeep'])
            self.assertIn('Renegade', jeep_hits[0]['text'])

    def test_off_topic_query_remains_blocked_by_semantic_gate_even_in_hybrid_mode(self):
        from src.services.rag_service import RAGService

        (self.manuals / 'polo.pdf').write_bytes(b'%PDF-1.4\n%polo\n')
        pages = [
            SimpleNamespace(extract_text=lambda: 'Manual sobre oleo do motor e fusivel da tomada 12V. ' * 2),
        ]
        with patch('src.services.rag_service.PdfReader', return_value=SimpleNamespace(pages=pages)):
            rag = RAGService(
                manuals_dir=str(self.manuals),
                persist_dir=str(self.indice),
                embedding_function=OrthogonalKeywordEmbedding(),
            )
            gated = rag.search_manual_gated('receita de bolo de chocolate', top_k=2, min_similarity=0.62)

        self.assertFalse(gated['sufficient'])
        self.assertLess(gated['max_similarity'], 0.62)

    def test_index_manuals_with_specific_vehicle_only_indexes_that_vehicle(self):
        from src.services.rag_service import RAGService

        (self.manuals / 'polo').mkdir()
        (self.manuals / 'jeep').mkdir()
        (self.manuals / 'polo' / 'polo.pdf').write_bytes(b'%PDF-1.4\n%polo\n')
        (self.manuals / 'jeep' / 'jeep.pdf').write_bytes(b'%PDF-1.4\n%jeep\n')

        read_paths = []

        def reader_for(path):
            read_paths.append(Path(path).name)
            if 'jeep' in str(path):
                return SimpleNamespace(pages=[
                    SimpleNamespace(extract_text=lambda: 'Manual Jeep Renegade: pressao de oleo e 4x4. ' * 2)
                ])
            return SimpleNamespace(pages=[
                SimpleNamespace(extract_text=lambda: 'Manual VW Polo: pressao de oleo e tomada 12V. ' * 2)
            ])

        with patch('src.services.rag_service.PdfReader', side_effect=reader_for):
            rag = RAGService(
                manuals_dir=str(self.manuals),
                persist_dir=str(self.indice),
                embedding_function=OrthogonalKeywordEmbedding(),
            )
            hits_polo = rag.search_manual_with_scores('pressao de oleo', top_k=3, vehicle='polo')
            self.assertEqual(read_paths, ['polo.pdf'])
            self.assertEqual([h['vehicle'] for h in hits_polo], ['polo'])

            hits_jeep = rag.search_manual_with_scores('pressao de oleo', top_k=3, vehicle='jeep')
            self.assertEqual(read_paths, ['polo.pdf', 'jeep.pdf'])
            self.assertEqual([h['vehicle'] for h in hits_jeep], ['jeep'])


if __name__ == '__main__':
    unittest.main()
