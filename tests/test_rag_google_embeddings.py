import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.services import usage_service


class FakeEmbeddingFunction:
    """Embedding determinístico offline para testar persistência e busca por hash."""

    def __init__(self, label='fake-embed'):
        self.label = label
        self.calls = []

    def name(self):
        return self.label

    def __call__(self, input):
        self.calls.append(list(input))
        return [self._vec(text) for text in input]

    def embed_query(self, input):
        return self(input)

    @staticmethod
    def _vec(text):
        digest = hashlib.sha256(text.encode('utf-8')).digest()
        return [b / 255.0 for b in digest[:8]]


class GoogleEmbeddingTests(unittest.TestCase):
    def test_google_embedding_function_batches_and_records_usage(self):
        from src.services.rag_service import GoogleGenAIEmbeddingFunction

        fake_client = Mock()
        fake_client.models.embed_content.side_effect = lambda model, contents: SimpleNamespace(
            embeddings=[SimpleNamespace(values=[0.1, 0.2, 0.3]) for _ in contents]
        )

        with patch('src.services.rag_service.record_api_call') as record_call:
            fn = GoogleGenAIEmbeddingFunction(
                api_key='fake-key',
                model_name='gemini-embedding-001',
                batch_size=2,
                client=fake_client,
            )
            vectors = fn(['texto 1', 'texto 2', 'texto 3'])

        self.assertEqual(len(vectors), 3)
        self.assertEqual(fake_client.models.embed_content.call_count, 2)
        self.assertEqual(record_call.call_count, 2)
        self.assertEqual(record_call.call_args.kwargs['model'], 'gemini-embedding-001')
        self.assertEqual(record_call.call_args.kwargs['operation'], 'embed_content')

    def test_google_embedding_retries_once_on_transient_rate_limit(self):
        from src.services.rag_service import GoogleGenAIEmbeddingFunction

        ok_resp = SimpleNamespace(embeddings=[SimpleNamespace(values=[0.5, 0.5])])
        fake_client = Mock()
        fake_client.models.embed_content.side_effect = [RuntimeError('429 RESOURCE_EXHAUSTED'), ok_resp]

        with patch('src.services.rag_service.record_api_call'), patch('src.services.rag_service.time.sleep'):
            fn = GoogleGenAIEmbeddingFunction(
                api_key='fake-key',
                model_name='gemini-embedding-001',
                client=fake_client,
            )
            vectors = fn(['consulta'])

        self.assertEqual(vectors, [[0.5, 0.5]])
        self.assertEqual(fake_client.models.embed_content.call_count, 2)

    def test_usage_service_has_configured_rate_for_google_embeddings(self):
        cost, basis = usage_service.estimate_call_cost(
            'gemini',
            'gemini-embedding-001',
            input_tokens=1_000_000,
            output_tokens=0,
        )
        self.assertAlmostEqual(float(cost), 0.15)
        self.assertIn('Free Tier', basis)


class PersistentHashIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp, ignore_errors=True))
        self.manuals = self.tmp / 'manuals'
        self.manuals.mkdir()
        self.indice = self.tmp / 'indice'

    def _write_fake_pdf(self, name, pages):
        pdf_path = self.manuals / name
        pdf_path.write_bytes(b'%PDF-1.4\n%' + name.encode('utf-8') + b'\n')
        return pdf_path

    def test_persistent_collection_does_not_revectorize_same_manual(self):
        from src.services.rag_service import RAGService

        self._write_fake_pdf('polo.pdf', ['p1'])
        fake_reader = SimpleNamespace(
            pages=[
                SimpleNamespace(extract_text=lambda: 'Pressao do oleo do motor muito baixa. Nao prosseguir! ' * 2),
                SimpleNamespace(extract_text=lambda: 'Tomada de 12V no console central com potencia maxima de 120W. ' * 2),
            ]
        )

        embed_fn = FakeEmbeddingFunction()
        with patch('src.services.rag_service.PdfReader', return_value=fake_reader):
            rag1 = RAGService(
                manuals_dir=str(self.manuals),
                persist_dir=str(self.indice),
                embedding_function=embed_fn,
            )
            rag1.index_manuals()
            calls_after_first = len(embed_fn.calls)

            embed_fn2 = FakeEmbeddingFunction()
            rag2 = RAGService(
                manuals_dir=str(self.manuals),
                persist_dir=str(self.indice),
                embedding_function=embed_fn2,
            )
            rag2.index_manuals()

        self.assertGreater(calls_after_first, 0)
        self.assertEqual(len(embed_fn2.calls), 0)
        self.assertTrue(rag2.indexed)

    def test_search_manual_with_scores_returns_cosine_similarity(self):
        from src.services.rag_service import RAGService

        self._write_fake_pdf('polo.pdf', ['p1'])
        fake_reader = SimpleNamespace(
            pages=[
                SimpleNamespace(extract_text=lambda: 'Pressao do oleo do motor muito baixa. Nao prosseguir! ' * 2),
            ]
        )
        embed_fn = FakeEmbeddingFunction()
        with patch('src.services.rag_service.PdfReader', return_value=fake_reader):
            rag = RAGService(
                manuals_dir=str(self.manuals),
                persist_dir=str(self.indice),
                embedding_function=embed_fn,
            )
            hits = rag.search_manual_with_scores('Pressao do oleo', top_k=1)

        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]['page'], 1)
        self.assertEqual(hits[0]['source'], 'polo.pdf')
        self.assertIn('similarity', hits[0])
        self.assertIn('distance', hits[0])


if __name__ == '__main__':
    unittest.main()
