import os
import tempfile
import unittest
from pathlib import Path

from chromadb.api.types import EmbeddingFunction

from src.services.rag_service import RAGService, keyword_tokens


class FakeEmbedding(EmbeddingFunction):
    def __init__(self):
        pass

    def __call__(self, input):
        return [[float(text.count(c)) + 0.01 for c in 'aeiou'] for text in input]

    @staticmethod
    def name():
        return 'fake-test'

    def get_config(self):
        return {}

    @staticmethod
    def build_from_config(config):
        return FakeEmbedding()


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
            Path(f'{manuals}/novo.pdf').write_bytes(b'%PDF-1.4')
            self.assertNotEqual(before, service._manuals_signature())
            after = service._manuals_signature()
            service.embedding_function.model_name = 'outro-modelo'
            self.assertNotEqual(after, service._manuals_signature())

    def test_vehicle_comes_from_subfolder_and_filters_search(self):
        with tempfile.TemporaryDirectory() as manuals:
            for folder in ('polo', 'jeep'):
                os.makedirs(f'{manuals}/{folder}')
                Path(f'{manuals}/{folder}/manual.pdf').write_bytes(b'%PDF-1.4')
            Path(f'{manuals}/solto.pdf').write_bytes(b'%PDF-1.4')
            service = RAGService(manuals_dir=manuals, persist_dir=None)
            self.assertEqual(service.list_vehicles(), ['geral', 'jeep', 'polo'])

            service.collection = service.chroma_client.get_or_create_collection(
                'teste', embedding_function=FakeEmbedding()
            )
            service.collection.add(
                ids=['p1', 'p2'],
                documents=['nivel do oleo do motor polo', 'nivel do oleo do motor jeep'],
                metadatas=[
                    {'source': 'a.pdf', 'page': 1, 'vehicle': 'polo'},
                    {'source': 'b.pdf', 'page': 2, 'vehicle': 'jeep'},
                ],
            )
            service.indexed = True
            for mode in ('hibrida', 'semantica'):
                results = service.search_pages('nível do óleo', top_k=3, mode=mode, vehicle='jeep')
                self.assertEqual([meta['vehicle'] for _, _, meta in results], ['jeep'])
            self.assertEqual(len(service.search_pages('nível do óleo', top_k=3)), 2)


if __name__ == '__main__':
    unittest.main()
