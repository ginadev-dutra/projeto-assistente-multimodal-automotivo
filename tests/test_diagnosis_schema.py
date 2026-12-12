import unittest

from src.schemas.diagnosis import DiagnosticReport


def report(urgency):
    return DiagnosticReport(
        simbolo_identificado='s',
        gravidade_urgencia=urgency,
        significado_manual='m',
        prognostico_contextual='p',
        acoes_recomendadas=['a'],
        resumo_oficina='r',
    )


class UrgencyNormalizationTests(unittest.TestCase):
    def test_long_or_inflected_answers_become_one_standard_word(self):
        cases = {
            'Alta': 'Alto',
            'Alto – risco de danos ao motor se não for corrigido': 'Alto',
            'crítico, pare agora': 'Crítico',
            'Média': 'Médio',
            'baixa.': 'Baixo',
            'Não determinada': 'Não determinada',
            'sem ideia': 'Não determinada',
        }
        for given, expected in cases.items():
            with self.subTest(given=given):
                self.assertEqual(report(given).gravidade_urgencia, expected)


if __name__ == '__main__':
    unittest.main()
