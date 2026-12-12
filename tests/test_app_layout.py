import unittest


class AppLayoutTests(unittest.TestCase):
    def test_manual_upload_is_the_first_input_component_in_the_ui(self):
        from app import app as app_module

        blocks = list(app_module.demo.blocks.values())
        labels = [getattr(b, 'label', None) for b in blocks if getattr(b, 'label', None)]
        manual_idx = next(i for i, lbl in enumerate(labels) if 'Manual do Veículo' in lbl)
        image_idx = next(i for i, lbl in enumerate(labels) if 'Foto do Painel' in lbl)
        audio_idx = next(i for i, lbl in enumerate(labels) if 'Áudio' in lbl)
        text_idx = next(i for i, lbl in enumerate(labels) if 'Detalhes em Texto' in lbl)

        self.assertLess(manual_idx, image_idx)
        self.assertLess(manual_idx, audio_idx)
        self.assertLess(manual_idx, text_idx)

    def test_ui_explains_that_providing_the_manual_improves_diagnosis(self):
        from app import app as app_module

        markdowns = [
            getattr(b, 'value', '')
            for b in app_module.demo.blocks.values()
            if type(b).__name__ == 'Markdown'
        ]
        joined = ' '.join(str(m) for m in markdowns).lower()
        self.assertIn('manual', joined)
        self.assertIn('diagnóstico', joined)
        self.assertIn('ajuda', joined)

    def test_vehicle_choices_helper_is_available(self):
        from app.app import vehicle_choices

        choices = vehicle_choices()
        self.assertTrue(isinstance(choices, list))
        self.assertGreaterEqual(len(choices), 1)


if __name__ == '__main__':
    unittest.main()
