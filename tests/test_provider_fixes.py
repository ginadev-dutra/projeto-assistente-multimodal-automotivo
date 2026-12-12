import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.services import usage_service
from src.services.llm_service import MultimodalLLMService

REPORT = {
    'simbolo_identificado': 'Óleo', 'gravidade_urgencia': 'Crítico',
    'significado_manual': 'm', 'prognostico_contextual': 'p',
    'acoes_recomendadas': ['parar'], 'resumo_oficina': 'r',
}


def groq_response():
    return SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(REPORT)))],
    )


def make_service(side_effect):
    service = MultimodalLLMService.__new__(MultimodalLLMService)
    service.groq_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=Mock(side_effect=side_effect)))
    )
    return service


class GroqRetryTests(unittest.TestCase):
    def test_transient_groq_error_is_retried_once_and_succeeds(self):
        service = make_service([RuntimeError('json_validate_failed'), groq_response()])
        with patch('src.services.llm_service.record_api_call') as record:
            report = service._generate_groq('prompt', 'req', 'text')
        self.assertEqual(report.simbolo_identificado, 'Óleo')
        self.assertEqual(service.groq_client.chat.completions.create.call_count, 2)
        self.assertEqual([c.kwargs['status'] for c in record.call_args_list], ['error', 'success'])

    def test_persistent_groq_error_returns_none_after_two_attempts(self):
        service = make_service(RuntimeError('boom'))
        with patch('src.services.llm_service.record_api_call') as record:
            self.assertIsNone(service._generate_groq('prompt', 'req', 'text'))
        self.assertEqual(service.groq_client.chat.completions.create.call_count, 2)
        self.assertEqual(record.call_count, 2)


class GeminiRateTests(unittest.TestCase):
    def test_gemini_fallback_models_used_in_the_app_have_configured_rates(self):
        for model, in_rate, out_rate in (
            ('gemini-3.5-flash-lite', 0.30, 2.50),
            ('gemini-3.7-flash', 0.75, 3.75),
        ):
            with self.subTest(model=model):
                cost, basis = usage_service.estimate_call_cost(
                    'gemini', model, input_tokens=1_000_000, output_tokens=1_000_000)
                self.assertAlmostEqual(float(cost), in_rate + out_rate)
                self.assertNotEqual(basis, 'rate_or_usage_unavailable')

    def test_groq_vision_model_has_configured_rate(self):
        cost, basis = usage_service.estimate_call_cost(
            'groq', 'qwen/qwen3.8-27b', input_tokens=1_000_000, output_tokens=1_000_000
        )
        self.assertAlmostEqual(float(cost), 4.80)
        self.assertIn('Groq', basis)


class GroqVisionFallbackTests(unittest.TestCase):
    def test_image_falls_back_to_groq_vision_when_gemini_is_unavailable(self):
        import tempfile
        from pathlib import Path
        from PIL import Image

        service = MultimodalLLMService.__new__(MultimodalLLMService)
        service.cache = {}
        service.client = None
        service.fallback_models = []
        create = Mock(return_value=groq_response())
        service.groq_client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )

        with tempfile.TemporaryDirectory() as tmp:
            image_path = Path(tmp) / 'painel.png'
            Image.new('RGB', (4, 4)).save(image_path)
            with patch('src.services.llm_service.record_api_call'):
                report = service.analyze_dashboard_alert(
                    image_path=str(image_path),
                    context_text='luz acesa',
                    rag_context='[Fonte: m.pdf - Pág. 17]\ntexto',
                    request_id='req-groq-vis',
                    modality='image',
                )

        self.assertEqual(report.simbolo_identificado, 'Óleo')
        kwargs = create.call_args.kwargs
        self.assertEqual(kwargs['messages'][1]['content'][1]['type'], 'image_url')
        self.assertTrue(kwargs['messages'][1]['content'][1]['image_url']['url'].startswith('data:image/jpeg;base64,'))

    def test_text_call_to_groq_sets_low_reasoning_effort_and_max_tokens(self):
        service = make_service([groq_response()])
        with patch('src.services.llm_service.record_api_call'):
            service._generate_groq('prompt', 'req', 'text')
        kwargs = service.groq_client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs['reasoning_effort'], 'low')
        self.assertEqual(kwargs['max_tokens'], 900)


if __name__ == '__main__':
    unittest.main()
