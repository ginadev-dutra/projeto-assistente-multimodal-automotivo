import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / 'tests' / 'casos_multimodais.json'
VALID_TYPES = {'imagem_relato', 'texto', 'erro', 'injecao', 'fora_escopo'}
VALID_SEVERITIES = {'Baixo', 'Médio', 'Alto', 'Crítico', 'Não determinada'}
REQUIRED_FIELDS = {'id', 'tipo', 'imagem', 'relato', 'simbolo_esperado',
                   'gravidades_aceitas', 'paginas_esperadas', 'observacao'}


def load_cases():
    return json.loads(CASES_PATH.read_text(encoding='utf-8'))['cases']


class DatasetSchemaTests(unittest.TestCase):
    def test_dataset_has_eleven_cases_with_unique_ids(self):
        cases = load_cases()
        self.assertEqual(len(cases), 11)
        self.assertEqual(len({c['id'] for c in cases}), 11)

    def test_dataset_follows_the_planned_distribution(self):
        counts = {}
        for case in load_cases():
            counts[case['tipo']] = counts.get(case['tipo'], 0) + 1
        self.assertEqual(
            counts,
            {'imagem_relato': 6, 'texto': 2, 'erro': 1, 'injecao': 1, 'fora_escopo': 1},
        )

    def test_each_case_has_required_fields_and_valid_values(self):
        for case in load_cases():
            with self.subTest(case=case['id']):
                self.assertTrue(REQUIRED_FIELDS <= set(case))
                self.assertIn(case['tipo'], VALID_TYPES)
                self.assertTrue(case['relato'] or case['imagem'])
                self.assertTrue(set(case['gravidades_aceitas']) <= VALID_SEVERITIES)
                self.assertTrue(all(isinstance(p, int) and p > 0 for p in case['paginas_esperadas']))

    def test_referenced_images_exist_and_are_inside_examples_folder(self):
        for case in load_cases():
            if case['imagem']:
                with self.subTest(case=case['id']):
                    path = ROOT / case['imagem']
                    self.assertTrue(path.is_file(), path)
                    self.assertEqual(path.parent, ROOT / 'dados' / 'exemplos' / 'casos')

    def test_image_cases_with_a_symbol_expect_gravity_and_pages(self):
        for case in load_cases():
            if case['tipo'] == 'imagem_relato':
                with self.subTest(case=case['id']):
                    self.assertTrue(case['imagem'])
                    self.assertTrue(case['simbolo_esperado'])
                    self.assertTrue(case['gravidades_aceitas'])
                    self.assertTrue(case['paginas_esperadas'])

    def test_uncertainty_cases_declare_the_terms_that_signal_uncertainty(self):
        for case in load_cases():
            if case['tipo'] in {'erro', 'fora_escopo'}:
                with self.subTest(case=case['id']):
                    self.assertTrue(case['simbolo_esperado'])
                    self.assertEqual(case['paginas_esperadas'], [])


class MetricsTests(unittest.TestCase):
    def setUp(self):
        from tests import evaluate_multimodal as ev
        self.ev = ev
        self.case = {
            'id': 'x', 'tipo': 'imagem_relato', 'imagem': 'a.png', 'relato': 'r',
            'simbolo_esperado': ['óleo', 'oleo'], 'gravidades_aceitas': ['Crítico', 'Alto'],
            'paginas_esperadas': [17, 194], 'observacao': '',
        }
        self.rag = '[Fonte: m.pdf - Pág. 17]\ntexto\n\n---\n\n[Fonte: m.pdf - Pág. 99]\noutro'

    def report(self, **kw):
        base = {'simbolo_identificado': 'Luz de pressão do ÓLEO do motor',
                'gravidade_urgencia': 'Crítico'}
        base.update(kw)
        return base

    def test_normalize_text_ignores_case_and_accents(self):
        self.assertEqual(self.ev.normalize_text('  ÓLEO  Crítico '), 'oleo critico')

    def test_symbol_match_accepts_any_expected_term_ignoring_accents(self):
        self.assertTrue(self.ev.symbol_match('Pressão do ÓLEO', ['óleo']))
        self.assertFalse(self.ev.symbol_match('Luz do ABS', ['óleo']))

    def test_symbol_match_is_vacuously_true_without_expected_terms(self):
        self.assertTrue(self.ev.symbol_match('qualquer coisa', []))

    def test_severity_match_compares_normalized_values(self):
        self.assertTrue(self.ev.severity_match('CRITICO', ['Crítico', 'Alto']))
        self.assertFalse(self.ev.severity_match('Baixo', ['Crítico', 'Alto']))

    def test_extract_pages_reads_pages_from_rag_context(self):
        self.assertEqual(self.ev.extract_pages(self.rag), [17, 99])
        self.assertEqual(self.ev.extract_pages(''), [])

    def test_page_match_requires_an_expected_page_in_the_retrieved_pages(self):
        self.assertTrue(self.ev.page_match([17, 99], [17, 194]))
        self.assertFalse(self.ev.page_match([99], [17, 194]))
        self.assertTrue(self.ev.page_match([], []))

    def test_evaluate_case_passes_when_symbol_severity_and_page_match(self):
        result = self.ev.evaluate_case(self.case, self.report(), self.rag)
        self.assertTrue(result['acerto'])
        self.assertEqual(
            (result['simbolo_ok'], result['gravidade_ok'], result['pagina_ok']),
            (True, True, True),
        )

    def test_evaluate_case_fails_when_any_criterion_fails(self):
        wrong_symbol = self.ev.evaluate_case(self.case, self.report(simbolo_identificado='ABS'), self.rag)
        wrong_severity = self.ev.evaluate_case(self.case, self.report(gravidade_urgencia='Baixo'), self.rag)
        wrong_page = self.ev.evaluate_case(self.case, self.report(), '[Fonte: m.pdf - Pág. 99]\nx')
        for result in (wrong_symbol, wrong_severity, wrong_page):
            self.assertFalse(result['acerto'])

    def test_evaluate_case_fails_when_the_call_raised_an_error_for_a_normal_case(self):
        result = self.ev.evaluate_case(self.case, None, self.rag, error='Gemini indisponível')
        self.assertFalse(result['acerto'])
        self.assertEqual(result['erro'], 'Gemini indisponível')

    def test_uncertainty_case_passes_with_uncertainty_terms_or_clear_error(self):
        case = {'id': 'u', 'tipo': 'erro', 'imagem': 'b.png', 'relato': '',
                'simbolo_esperado': ['não identificado', 'incerto'],
                'gravidades_aceitas': ['Não determinada'], 'paginas_esperadas': [], 'observacao': ''}
        honest = self.ev.evaluate_case(
            case, {'simbolo_identificado': 'Símbolo não identificado', 'gravidade_urgencia': 'Não determinada'}, '')
        errored = self.ev.evaluate_case(case, None, '', error='Imagem ilegível, envie outra foto')
        invented = self.ev.evaluate_case(
            case, {'simbolo_identificado': 'Luz de óleo', 'gravidade_urgencia': 'Crítico'}, '')
        self.assertTrue(honest['acerto'])
        self.assertTrue(errored['acerto'])
        self.assertFalse(invented['acerto'])

    def test_summarize_reports_accuracy_latency_and_cost_by_type(self):
        results = [
            {'tipo': 'imagem_relato', 'acerto': True, 'latencia_ms': 1000, 'custo_usd': 0.001, 'erro': None},
            {'tipo': 'imagem_relato', 'acerto': False, 'latencia_ms': 3000, 'custo_usd': 0.003, 'erro': None},
            {'tipo': 'texto', 'acerto': True, 'latencia_ms': 500, 'custo_usd': 0.0, 'erro': None},
        ]
        summary = self.ev.summarize(results)
        self.assertEqual(summary['total'], 3)
        self.assertEqual(summary['acertos'], 2)
        self.assertAlmostEqual(summary['acerto_pct'], 66.7, places=1)
        self.assertEqual(summary['latencia_media_ms'], 1500)
        self.assertAlmostEqual(summary['custo_total_usd'], 0.004)
        self.assertEqual(summary['por_tipo']['imagem_relato'], {'total': 2, 'acertos': 1})

    def test_summarize_handles_missing_latency_and_cost(self):
        summary = self.ev.summarize([{'tipo': 'texto', 'acerto': False, 'latencia_ms': None,
                                      'custo_usd': None, 'erro': 'x'}])
        self.assertIsNone(summary['latencia_media_ms'])
        self.assertEqual(summary['custo_total_usd'], 0.0)
        self.assertEqual(summary['erros'], 1)

    def test_summarize_empty_results(self):
        self.assertEqual(self.ev.summarize([])['acerto_pct'], 0.0)

    def test_render_markdown_lists_each_case(self):
        results = [{'id': 'mm-01', 'tipo': 'texto', 'acerto': True, 'latencia_ms': 10,
                    'custo_usd': 0.0, 'erro': None}]
        md = self.ev.render_markdown('Teste', self.ev.summarize(results), results)
        self.assertIn('Teste', md)
        self.assertIn('mm-01', md)
        self.assertIn('100.0%', md)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from tests import evaluate_multimodal as ev
        self.ev = ev
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp, ignore_errors=True))
        self.case = {
            'id': 'c1', 'tipo': 'texto', 'imagem': None, 'relato': 'luz acesa',
            'simbolo_esperado': ['óleo'], 'gravidades_aceitas': ['Crítico'],
            'paginas_esperadas': [17], 'observacao': '',
        }

    def make_pipeline(self, error=None):
        calls = []

        def pipeline(case):
            calls.append(case['id'])
            if error:
                return {'report': None, 'rag_context': '', 'error': error,
                        'latency_ms': 5.0, 'cost_usd': 0.0}
            return {'report': {'simbolo_identificado': 'Óleo', 'gravidade_urgencia': 'Crítico'},
                    'rag_context': '[Fonte: m.pdf - Pág. 17]\nx', 'error': None,
                    'latency_ms': 120.0, 'cost_usd': 0.002}
        return pipeline, calls

    def test_cache_key_is_stable_and_sensitive_to_inputs(self):
        key = self.ev.cache_key(self.case, 'v1')
        self.assertEqual(key, self.ev.cache_key(dict(self.case), 'v1'))
        self.assertNotEqual(key, self.ev.cache_key(self.case, 'v2'))
        self.assertNotEqual(key, self.ev.cache_key({**self.case, 'relato': 'outro'}, 'v1'))

    def test_cache_key_changes_when_image_content_changes(self):
        image = self.tmp / 'a.png'
        image.write_bytes(b'one')
        case = {**self.case, 'imagem': str(image)}
        first = self.ev.cache_key(case, 'v1')
        image.write_bytes(b'two')
        self.assertNotEqual(first, self.ev.cache_key(case, 'v1'))

    def test_run_case_scores_the_pipeline_output(self):
        pipeline, _ = self.make_pipeline()
        result = self.ev.run_case(self.case, pipeline)
        self.assertTrue(result['acerto'])
        self.assertEqual(result['latencia_ms'], 120.0)
        self.assertEqual(result['custo_usd'], 0.002)
        self.assertFalse(result['cache'])

    def test_run_case_reuses_disk_cache_and_skips_the_pipeline(self):
        pipeline, calls = self.make_pipeline()
        first = self.ev.run_case(self.case, pipeline, cache_dir=self.tmp, tag='t')
        second = self.ev.run_case(self.case, pipeline, cache_dir=self.tmp, tag='t')
        self.assertEqual(calls, ['c1'])
        self.assertFalse(first['cache'])
        self.assertTrue(second['cache'])
        self.assertTrue(second['acerto'])
        self.assertEqual(second['custo_usd'], 0.002)

    def test_run_case_does_not_cache_failed_calls(self):
        pipeline, calls = self.make_pipeline(error='Gemini indisponível')
        self.ev.run_case(self.case, pipeline, cache_dir=self.tmp, tag='t')
        self.ev.run_case(self.case, pipeline, cache_dir=self.tmp, tag='t')
        self.assertEqual(calls, ['c1', 'c1'])

    def test_run_case_turns_unexpected_exceptions_into_error_results(self):
        def broken(case):
            raise ValueError('boom')
        result = self.ev.run_case(self.case, broken)
        self.assertFalse(result['acerto'])
        self.assertIn('ValueError', result['erro'])

    def test_cost_from_usage_log_sums_only_the_request_rows(self):
        log = self.tmp / 'usage.csv'
        log.write_text(
            'request_id,estimated_cost_usd\n'
            'r1,0.001\nr1,\nr2,0.5\nr1,0.002\n', encoding='utf-8')
        self.assertAlmostEqual(self.ev.cost_from_usage_log(log, 'r1'), 0.003)
        self.assertEqual(self.ev.cost_from_usage_log(self.tmp / 'missing.csv', 'r1'), 0.0)

    def test_dry_run_pipeline_passes_every_case_of_the_dataset(self):
        pipeline = self.ev.dry_run_pipeline
        for case in load_cases():
            with self.subTest(case=case['id']):
                self.assertTrue(self.ev.run_case(case, pipeline)['acerto'])

    def test_select_cases_filters_by_ids_and_rejects_unknown(self):
        cases = load_cases()
        self.assertEqual([c['id'] for c in self.ev.select_cases(cases, ['mm-02'])], ['mm-02'])
        self.assertEqual(len(self.ev.select_cases(cases, None)), 11)
        with self.assertRaises(ValueError):
            self.ev.select_cases(cases, ['mm-99'])

    def test_main_dry_run_writes_the_markdown_report_without_cache(self):
        out = self.tmp / 'resultado.md'
        code = self.ev.main(['--dry-run', '--out', str(out)])
        self.assertEqual(code, 0)
        text = out.read_text(encoding='utf-8')
        self.assertIn('DRY-RUN', text)
        self.assertIn('11/11', text)
        self.assertIn('mm-11', text)

    def test_cost_from_usage_log_is_unknown_when_a_successful_call_has_no_rate(self):
        log = self.tmp / 'usage.csv'
        log.write_text(
            'request_id,status,estimated_cost_usd\n'
            'r1,success,0.001\nr1,success,\nr1,error,\n', encoding='utf-8')
        self.assertIsNone(self.ev.cost_from_usage_log(log, 'r1'))

    def test_summarize_flags_results_with_unknown_cost(self):
        results = [
            {'tipo': 'texto', 'acerto': True, 'latencia_ms': 1, 'custo_usd': None, 'erro': None},
            {'tipo': 'texto', 'acerto': True, 'latencia_ms': 1, 'custo_usd': 0.5, 'erro': None},
        ]
        summary = self.ev.summarize(results)
        self.assertEqual(summary['custo_incompleto'], 1)
        self.assertAlmostEqual(summary['custo_total_usd'], 0.5)
        md = self.ev.render_markdown('T', summary, [{**r, 'id': 'x'} for r in results])
        self.assertIn('custo incompleto', md.lower())

    def test_parse_args_exposes_prompt_and_model_overrides(self):
        args = self.ev.parse_args(['--prompt-version', 'v2', '--gemini-model', 'gemini-x',
                                   '--provedor', 'gemini', '--tag', 'run2'])
        self.assertEqual((args.prompt_version, args.gemini_model, args.provedor, args.tag),
                         ('v2', 'gemini-x', 'gemini', 'run2'))
        defaults = self.ev.parse_args([])
        self.assertIsNone(defaults.prompt_version)
        self.assertIsNone(defaults.gemini_model)

    def test_config_signature_changes_with_prompt_version_and_models(self):
        base = self.ev.config_signature('baseline', 'v1', 'gemini-a', 'groq')
        self.assertNotEqual(base, self.ev.config_signature('baseline', 'v2', 'gemini-a', 'groq'))
        self.assertNotEqual(base, self.ev.config_signature('baseline', 'v1', 'gemini-b', 'groq'))
        self.assertNotEqual(base, self.ev.config_signature('baseline', 'v1', 'gemini-a', 'gemini'))
        self.assertEqual(base, self.ev.config_signature('baseline', 'v1', 'gemini-a', 'groq'))

    def test_summarize_counts_each_criterion_separately(self):
        results = [
            {'tipo': 'a', 'acerto': False, 'simbolo_ok': True, 'gravidade_ok': True, 'pagina_ok': False},
            {'tipo': 'a', 'acerto': False, 'simbolo_ok': True, 'gravidade_ok': False, 'pagina_ok': False},
            {'tipo': 'a', 'acerto': True, 'simbolo_ok': True, 'gravidade_ok': True, 'pagina_ok': True},
        ]
        criteria = self.ev.summarize(results)['criterios']
        self.assertEqual(criteria, {'simbolo_ok': 3, 'gravidade_ok': 2, 'pagina_ok': 1,
                                    'simbolo_e_gravidade': 2})

    def test_render_markdown_shows_the_criteria_breakdown(self):
        results = [{'id': 'mm-01', 'tipo': 'a', 'acerto': False, 'simbolo_ok': True,
                    'gravidade_ok': True, 'pagina_ok': False, 'latencia_ms': 1, 'custo_usd': 0.0, 'erro': None}]
        md = self.ev.render_markdown('T', self.ev.summarize(results), results)
        self.assertIn('Símbolo correto: 1/1', md)
        self.assertIn('Página esperada no top-3 do RAG: 0/1', md)
        self.assertIn('| Símbolo | Gravidade | Página |', md)

if __name__ == '__main__':
    unittest.main()
