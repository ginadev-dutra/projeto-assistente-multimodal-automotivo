import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.test_rag_google_embeddings import FakeEmbeddingFunction


class DynamicManualTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp, ignore_errors=True))
        self.manuals = self.tmp / 'manuals'
        self.manuals.mkdir()
        (self.manuals / 'padrao.pdf').write_bytes(b'%PDF-1.4\n%padrao\n')
        self.indice = self.tmp / 'indice'

    def test_load_pdf_file_switches_active_collection_and_restores_default(self):
        from src.services.rag_service import RAGService

        custom_pdf = self.tmp / 'civic.pdf'
        custom_pdf.write_bytes(b'%PDF-1.4\n%civic\n')

        def reader_for(path):
            if 'civic' in str(path):
                return SimpleNamespace(pages=[
                    SimpleNamespace(extract_text=lambda: 'Manual Civic: calibragem recomendada 32 PSI nos pneus dianteiros. ' * 2)
                ])
            return SimpleNamespace(pages=[
                SimpleNamespace(extract_text=lambda: 'Manual Polo: tomada 12V no console central ate 120 W. ' * 2)
            ])

        embed_fn = FakeEmbeddingFunction()
        with patch('src.services.rag_service.PdfReader', side_effect=reader_for):
            rag = RAGService(
                manuals_dir=str(self.manuals),
                persist_dir=str(self.indice),
                embedding_function=embed_fn,
            )
            info = rag.load_pdf_file(str(custom_pdf))
            self.assertIn('civic.pdf', info['label'])
            self.assertEqual(info['pages'], 1)
            self.assertIn('32 PSI', rag.search_manual('pneus', top_k=1))

            default_info = rag.use_default_manual()
            self.assertIn('padrao.pdf', default_info['label'])
            self.assertIn('120 W', rag.search_manual('tomada 12V', top_k=1))

    def test_load_pdf_file_rejects_non_pdf_or_scanned_empty_pdf(self):
        from src.services.rag_service import RAGService

        txt_file = self.tmp / 'notas.txt'
        txt_file.write_text('nao e pdf', encoding='utf-8')
        scanned_pdf = self.tmp / 'escaneado.pdf'
        scanned_pdf.write_bytes(b'%PDF-1.4\n%img\n')

        embed_fn = FakeEmbeddingFunction()
        rag = RAGService(
            manuals_dir=str(self.manuals),
            persist_dir=str(self.indice),
            embedding_function=embed_fn,
        )
        with self.assertRaisesRegex(ValueError, 'PDF'):
            rag.load_pdf_file(str(txt_file))

        empty_reader = SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda: '   ')])
        with patch('src.services.rag_service.PdfReader', return_value=empty_reader):
            with self.assertRaisesRegex(ValueError, 'texto extraível'):
                rag.load_pdf_file(str(scanned_pdf))

    def test_app_handler_updates_manual_status_gracefully(self):
        from app.app import handle_manual_upload

        msg_err = handle_manual_upload(str(self.tmp / 'inexistente.pdf'))
        self.assertIn('⚠️', msg_err)

    def test_hybrid_option2_uses_upload_embedding_for_dynamic_pdf_and_default_for_manuals(self):
        from src.services.rag_service import RAGService

        custom_pdf = self.tmp / 'custom.pdf'
        custom_pdf.write_bytes(b'%PDF-1.4\n%custom\n')

        default_embed = FakeEmbeddingFunction(label='google_default')
        upload_embed = FakeEmbeddingFunction(label='fastembed_upload')

        fake_reader = SimpleNamespace(pages=[
            SimpleNamespace(extract_text=lambda: 'Manual customizado: pressao do oleo e tomada 12V. ' * 2)
        ])
        with patch('src.services.rag_service.PdfReader', return_value=fake_reader):
            rag = RAGService(
                manuals_dir=str(self.manuals),
                persist_dir=str(self.indice),
                embedding_function=default_embed,
                upload_embedding_function=upload_embed,
            )
            rag.index_manuals()
            self.assertGreater(len(default_embed.calls), 0)
            self.assertEqual(len(upload_embed.calls), 0)

            rag.load_pdf_file(str(custom_pdf))
            self.assertGreater(len(upload_embed.calls), 0)


if __name__ == '__main__':
    unittest.main()
