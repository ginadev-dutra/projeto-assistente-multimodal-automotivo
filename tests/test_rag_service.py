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
        return [[1.0, 1.0] for _ in input]  # tudo igualmente próximo: isola o filtro por veículo

    @staticmethod
    def name():
        return 'fake-test'

    def get_config(self):
        return {}

    @staticmethod
    def build_from_config(config):
        return FakeEmbedding()


class OrthogonalEmbedding(FakeEmbedding):
    """Textos com 'oleo' ficam em um eixo e todo o resto no outro (distância de cosseno 1)."""

    def __call__(self, input):
        return [[1.0, 0.0] if 'oleo' in text else [0.0, 1.0] for text in input]

    @staticmethod
    def name():
        return 'orthogonal-test'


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
        with tempfile.TemporaryDirectory() as manuals, tempfile.TemporaryDirectory() as index:
            service = RAGService(
                manuals_dir=manuals, persist_dir=index, embedding_provider='fastembed'
            )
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

    def test_irrelevant_query_returns_clear_no_result_message(self):
        with tempfile.TemporaryDirectory() as manuals:
            service = RAGService(manuals_dir=manuals, persist_dir=None)
            service.collection = service.chroma_client.get_or_create_collection(
                'teste-relevancia', embedding_function=OrthogonalEmbedding()
            )
            service.collection.add(
                ids=['p1'], documents=['oleo do motor'],
                metadatas=[{'source': 'a.pdf', 'page': 1, 'vehicle': 'polo'}],
            )
            service.indexed = True
            self.assertEqual(service.search_pages('receita de bolo', top_k=3), [])
            message = service.search_manual('receita de bolo', vehicle='polo')
            self.assertIn('Nenhum trecho do manual do veículo "polo"', message)
            self.assertIn('oleo do motor', service.search_manual('oleo do motor', vehicle='polo'))


if __name__ == '__main__':
    unittest.main()
