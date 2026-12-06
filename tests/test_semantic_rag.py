import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.schemas.diagnosis import Stage1Query
from tests.test_rag_google_embeddings import FakeEmbeddingFunction


class KeywordEmbeddingFunction:
    """Embedding offline baseado em presença de termos-chave para testar gate semântico."""

    KEYWORDS = ('oleo', 'pressao', 'freio', 'abs', 'tomada', '12v', 'pneu', 'bateria')

    def name(self):
        return 'keyword_test'

    def __call__(self, input):
        return [self._vec(t) for t in input]

    def embed_query(self, input):
        return self(input)

    def _vec(self, text):
        low = text.lower()
        vec = [1.0 if kw in low else 0.0 for kw in self.KEYWORDS]
        if sum(vec) == 0:
            # Direção ortogonal para textos fora do domínio
            return [0.0] * len(self.KEYWORDS) + [1.0]
        return vec + [0.0]


class SemanticGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp, ignore_errors=True))
        self.manuals = self.tmp / 'manuals'
        self.manuals.mkdir()
        (self.manuals / 'manual.pdf').write_bytes(b'%PDF-1.4\n%test\n')
        self.indice = self.tmp / 'indice'

        pages = [
            SimpleNamespace(extract_text=lambda: 'Pressao do oleo do motor muito baixa. Nao prosseguir! ' * 2),
            SimpleNamespace(extract_text=lambda: 'Tomada 12V no console central potencia maxima 120W. ' * 2),
            SimpleNamespace(extract_text=lambda: 'Sistema ABS avariado procurar oficina autorizada. ' * 2),
        ]
        self.fake_reader = SimpleNamespace(pages=pages)

    def test_relevant_query_passes_semantic_gate_and_returns_expected_page(self):
        from src.services.rag_service import RAGService

        with patch('src.services.rag_service.PdfReader', return_value=self.fake_reader):
            rag = RAGService(
                manuals_dir=str(self.manuals),
                persist_dir=str(self.indice),
                embedding_function=KeywordEmbeddingFunction(),
            )
            res = rag.search_manual_gated('pressao do oleo baixa', top_k=2, min_similarity=0.62)

        self.assertTrue(res['sufficient'])
        self.assertGreaterEqual(res['max_similarity'], 0.62)
        self.assertIn(1, res['pages'])
        self.assertIn('Pág. 1', res['context_text'])

    def test_off_topic_query_is_blocked_by_semantic_gate(self):
        from src.services.rag_service import RAGService

        with patch('src.services.rag_service.PdfReader', return_value=self.fake_reader):
            rag = RAGService(
                manuals_dir=str(self.manuals),
                persist_dir=str(self.indice),
                embedding_function=KeywordEmbeddingFunction(),
            )
            res = rag.search_manual_gated('receita de bolo de chocolate', top_k=2, min_similarity=0.62)

        self.assertFalse(res['sufficient'])
        self.assertLess(res['max_similarity'], 0.62)
        self.assertIn('insuficiente', res['context_text'].lower())

    def test_empty_query_does_not_call_embeddings_and_returns_insufficient(self):
        from src.services.rag_service import RAGService

        class FailOnCallEmbedding(FakeEmbeddingFunction):
            def __call__(self, input):
                raise AssertionError('nao deveria chamar embedding com query vazia')

        rag = RAGService(
            manuals_dir=str(self.manuals),
            persist_dir=str(self.indice),
            embedding_function=FailOnCallEmbedding(),
        )
        rag.indexed = True
        self.assertEqual(rag.search_manual_with_scores('   '), [])
        res = rag.search_manual_gated('')
        self.assertFalse(res['sufficient'])
        self.assertIn('insuficiente', res['context_text'].lower())


class TwoStageQueryExtractionTests(unittest.TestCase):
    def test_extract_search_query_uses_stage1_model_for_image(self):
        from src.services.llm_service import MultimodalLLMService

        service = MultimodalLLMService.__new__(MultimodalLLMService)
        service.stage1_models = ['gemini-3.1-flash-lite']
        service.groq_client = None
        payload = json.dumps({
            'simbolo_aparente': 'Pressão do óleo do motor',
            'query_busca_manual': 'luz de aviso pressão do óleo do motor',
            'eh_sobre_veiculo': True,
        })
        service.client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=Mock(return_value=SimpleNamespace(text=payload, usage_metadata=None))
            )
        )

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / 'painel.png'
            from PIL import Image
            Image.new('RGB', (10, 10)).save(img_path)

            with patch('src.services.llm_service.record_api_call'):
                q = service.extract_search_query(
                    image_path=str(img_path),
                    context_text='essa luz vermelha acendeu',
                    request_id='req-1',
                    modality='image',
                )

        self.assertIsInstance(q, Stage1Query)
        self.assertIn('óleo', q.query_busca_manual.lower())
        self.assertTrue(q.eh_sobre_veiculo)

    def test_extract_search_query_falls_back_cleanly_without_providers(self):
        from src.services.llm_service import MultimodalLLMService

        service = MultimodalLLMService.__new__(MultimodalLLMService)
        service.client = None
        service.groq_client = None
        service.stage1_models = []

        q = service.extract_search_query(
            image_path=None,
            context_text='Qual a potência máxima da tomada 12V?',
            request_id='req-2',
            modality='text',
        )
        self.assertIsInstance(q, Stage1Query)
        self.assertIn('12V', q.query_busca_manual)
        self.assertTrue(q.eh_sobre_veiculo)


if __name__ == '__main__':
    unittest.main()
