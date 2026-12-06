import unittest

from src.schemas.diagnosis import DiagnosticReport


def make_report(symbol='Óleo', severity='Alto', pages=None):
    return DiagnosticReport(
        simbolo_identificado=symbol,
        gravidade_urgencia=severity,
        significado_manual='Significado do manual.',
        prognostico_contextual='Prognóstico contextual.',
        acoes_recomendadas=['Ação 1'],
        resumo_oficina='Resumo oficina.',
        paginas_citadas=pages or [17],
        confianca='Alta',
    )


class MemoryWindowTests(unittest.TestCase):
    def test_window_keeps_up_to_five_turns_and_drops_oldest_on_sixth(self):
        from src.services.memory_service import MAX_HISTORY_TURNS, append_turn

        self.assertEqual(MAX_HISTORY_TURNS, 5)
        history = []
        for idx in range(1, 7):
            history = append_turn(
                history,
                question=f'Pergunta {idx}',
                report=make_report(symbol=f'Simbolo {idx}'),
            )

        self.assertEqual(len(history), 5)
        self.assertEqual([t['pergunta'] for t in history], [
            'Pergunta 2', 'Pergunta 3', 'Pergunta 4', 'Pergunta 5', 'Pergunta 6'
        ])
        self.assertNotIn('Pergunta 1', [t['pergunta'] for t in history])

    def test_append_turn_does_not_mutate_input_list_and_compacts_long_text(self):
        from src.services.memory_service import append_turn

        original = []
        updated = append_turn(original, question='X' * 500, report=make_report())
        self.assertEqual(original, [])
        self.assertEqual(len(updated), 1)
        self.assertLessEqual(len(updated[0]['pergunta']), 220)

    def test_format_history_for_prompt_and_ui(self):
        from src.services.memory_service import append_turn, format_history_for_prompt, format_history_for_ui

        self.assertIn('Nenhuma', format_history_for_prompt([]))
        self.assertIn('0/5', format_history_for_ui([]))

        history = append_turn([], question='Luz amarela ABS acendeu', report=make_report('ABS', 'Médio', [133]))
        prompt_block = format_history_for_prompt(history)
        ui_block = format_history_for_ui(history)

        self.assertIn('Turno 1', prompt_block)
        self.assertIn('ABS', prompt_block)
        self.assertIn('1/5', ui_block)
        self.assertIn('Luz amarela ABS acendeu', ui_block)


if __name__ == '__main__':
    unittest.main()
