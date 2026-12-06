import unittest

from src.schemas.diagnosis import DiagnosticReport, requires_human_review

BASE = {
    'simbolo_identificado': 'Pressão do óleo', 'gravidade_urgencia': 'Alto',
    'significado_manual': 'm', 'prognostico_contextual': 'p',
    'acoes_recomendadas': ['Parar o veículo'], 'resumo_oficina': 'r',
}


def make(**kw):
    return DiagnosticReport(**{**BASE, **kw})


class HumanReviewRuleTests(unittest.TestCase):
    def test_critical_severity_requires_review(self):
        self.assertTrue(requires_human_review(make(gravidade_urgencia='Crítico')))
        self.assertTrue(requires_human_review(make(gravidade_urgencia='CRITICO')))

    def test_low_confidence_requires_review(self):
        self.assertTrue(requires_human_review(make(confianca='Baixa')))
        self.assertTrue(requires_human_review(make(confianca='baixa')))

    def test_undetermined_severity_requires_review(self):
        self.assertTrue(requires_human_review(make(gravidade_urgencia='Não determinada')))

    def test_confident_non_critical_report_does_not_require_review(self):
        for severity in ('Baixo', 'Médio', 'Alto'):
            with self.subTest(severity=severity):
                self.assertFalse(requires_human_review(make(gravidade_urgencia=severity, confianca='Alta')))
                self.assertFalse(requires_human_review(make(gravidade_urgencia=severity)))


class ReportRenderingTests(unittest.TestCase):
    def setUp(self):
        from app.app import render_report
        self.render = render_report

    def test_review_notice_is_shown_first_for_critical_reports(self):
        md = self.render(make(gravidade_urgencia='Crítico'))
        self.assertIn('revisão', md.lower())
        self.assertLess(md.lower().index('revisão'), md.index('Símbolo Identificado'))

    def test_no_notice_for_confident_non_critical_reports(self):
        md = self.render(make(gravidade_urgencia='Médio', confianca='Alta'))
        self.assertNotIn('revisão', md.lower())

    def test_report_shows_what_the_system_understood(self):
        md = self.render(make(paginas_citadas=[17, 194], confianca='Alta'))
        self.assertIn('Pressão do óleo', md)
        self.assertIn('17', md)
        self.assertIn('Alta', md)
        self.assertIn('Parar o veículo', md)


if __name__ == '__main__':
    unittest.main()
