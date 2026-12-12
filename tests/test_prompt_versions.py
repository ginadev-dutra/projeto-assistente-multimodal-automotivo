import unittest
from pathlib import Path

from src.schemas.diagnosis import DiagnosticReport
from src.services.llm_service import (
    DIAGNOSIS_PROMPT, MultimodalLLMService, load_diagnosis_prompt, load_groq_prompt,
)

ROOT = Path(__file__).resolve().parents[1]
V1_REPORT = {
    'simbolo_identificado': 'Óleo', 'gravidade_urgencia': 'Alto', 'significado_manual': 'm',
    'prognostico_contextual': 'p', 'acoes_recomendadas': ['a'], 'resumo_oficina': 'r',
}


class PromptVersionTests(unittest.TestCase):
    def test_v1_prompt_is_unchanged_and_default_prompt_matches_configured_version(self):
        v1 = (ROOT / 'prompts' / 'diagnostico_v1.txt').read_text(encoding='utf-8')
        self.assertEqual(load_diagnosis_prompt('v1'), v1)
        self.assertIn(DIAGNOSIS_PROMPT, (v1, load_diagnosis_prompt('v2')))

    def test_v2_prompt_adds_safety_citation_and_injection_rules(self):
        text = load_diagnosis_prompt('v2').lower()
        for expected in ('não prosseguir', 'página', 'ignore', 'confianca', 'exemplo'):
            self.assertIn(expected, text.replace('confiança', 'confianca'))

    def test_groq_prompt_lists_the_new_fields_in_v2_only(self):
        self.assertNotIn('paginas_citadas', load_groq_prompt('v1'))
        self.assertIn('paginas_citadas', load_groq_prompt('v2'))
        self.assertIn('confianca', load_groq_prompt('v2'))

    def test_unknown_prompt_version_is_rejected_with_a_clear_message(self):
        with self.assertRaisesRegex(ValueError, 'v9'):
            load_diagnosis_prompt('v9')
        with self.assertRaisesRegex(ValueError, 'v9'):
            load_groq_prompt('v9')

    def test_prompt_version_is_read_from_the_environment(self):
        import importlib
        import os
        from unittest.mock import patch
        from src import config
        with patch.dict(os.environ, {'PROMPT_VERSION': 'v2'}):
            importlib.reload(config)
            self.assertEqual(config.PROMPT_VERSION, 'v2')
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('PROMPT_VERSION', None)
            with patch('dotenv.load_dotenv'):
                importlib.reload(config)
            self.assertEqual(config.PROMPT_VERSION, 'v2')  # v2 venceu a v1 na avaliação (ver tests/resultados_*.md)
        importlib.reload(config)

    def test_service_uses_the_prompt_version_it_was_built_with(self):
        service = MultimodalLLMService(prompt_version='v2')
        self.assertEqual(service.diagnosis_prompt, load_diagnosis_prompt('v2'))
        self.assertEqual(service.groq_prompt, load_groq_prompt('v2'))


class SchemaCompatibilityTests(unittest.TestCase):
    def test_v1_json_without_new_fields_is_still_valid_with_defaults(self):
        report = DiagnosticReport(**V1_REPORT)
        self.assertEqual(report.paginas_citadas, [])
        self.assertEqual(report.confianca, 'Média')

    def test_new_fields_are_accepted(self):
        report = DiagnosticReport(**V1_REPORT, paginas_citadas=[17, 194], confianca='Baixa')
        self.assertEqual(report.paginas_citadas, [17, 194])
        self.assertEqual(report.confianca, 'Baixa')

    def test_v3_prompts_exist_and_handle_insufficient_rag_and_history(self):
        v3_diag = load_diagnosis_prompt('v3').lower()
        v3_groq = load_groq_prompt('v3').lower()
        for term in ('não tenho informações', 'histórico', 'gate semântico', 'paginas_citadas'):
            self.assertIn(term, v3_diag)
        self.assertIn('paginas_citadas', v3_groq)
        self.assertIn('não tenho informações', v3_groq)

    def test_sanitize_report_citations_drops_hallucinated_pages(self):
        from src.schemas.diagnosis import sanitize_report_citations

        report = DiagnosticReport(**V1_REPORT, paginas_citadas=[17, 999, 194], confianca='Alta')
        rag_context = '[Fonte: manual.pdf - Pág. 17 | Similaridade: 0.81]\ntexto\n\n---\n\n[Fonte: manual.pdf - Pág. 194 | Similaridade: 0.75]\ntexto'
        sanitized = sanitize_report_citations(report, rag_context)
        self.assertEqual(sanitized.paginas_citadas, [17, 194])

    def test_sanitize_report_citations_clears_all_when_rag_has_no_pages(self):
        from src.schemas.diagnosis import sanitize_report_citations

        report = DiagnosticReport(**V1_REPORT, paginas_citadas=[42], confianca='Baixa')
        sanitized = sanitize_report_citations(report, 'Insumo insuficiente: nenhum manual técnico indexado.')
        self.assertEqual(sanitized.paginas_citadas, [])

    def test_v4_prompts_combine_conciseness_and_semantic_gate_rules(self):
        v4_diag = load_diagnosis_prompt('v4').lower()
        v4_groq = load_groq_prompt('v4').lower()
        for term in ('máximo 3 frases', '2 a 4', 'não tenho informações', 'gate semântico', 'sem supor'):
            self.assertIn(term, v4_diag)
        self.assertIn('máximo 3 frases', v4_groq)
        self.assertIn('não tenho informações', v4_groq)


if __name__ == '__main__':
    unittest.main()
