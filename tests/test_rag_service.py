import tempfile
import unittest

from src.services.rag_service import RAGService, keyword_tokens


class RAGServiceTests(unittest.TestCase):
    def test_keyword_tokens_drop_accents_and_stop_words(self):
        self.assertEqual(
            keyword_tokens('Qual é a pressão dos pneus?'), ['pressao', 'pneus']
        )

    def test_empty_manuals_folder_returns_clear_message(self):
        with tempfile.TemporaryDirectory() as manuals, tempfile.TemporaryDirectory() as index:
            service = RAGService(manuals_dir=manuals, persist_dir=index)
            self.assertIn('Nenhum manual', service.search_manual('óleo'))

    def test_signature_changes_with_embedding_model_and_manuals(self):
        with tempfile.TemporaryDirectory() as manuals:
            service = RAGService(manuals_dir=manuals, persist_dir=None)
            before = service._manuals_signature()
            open(f'{manuals}/novo.pdf', 'wb').write(b'%PDF-1.4')
            self.assertNotEqual(before, service._manuals_signature())
            after = service._manuals_signature()
            service.embedding_function.model_name = 'outro-modelo'
            self.assertNotEqual(after, service._manuals_signature())


if __name__ == '__main__':
    unittest.main()
