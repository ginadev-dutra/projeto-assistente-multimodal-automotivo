import unicodedata
from typing import List

from pydantic import BaseModel, Field, field_validator

URGENCY_LEVELS = ('Baixo', 'Médio', 'Alto', 'Crítico')
UNDETERMINED_URGENCY = 'Não determinada'
_URGENCY_BY_STEM = {'baix': 'Baixo', 'med': 'Médio', 'alt': 'Alto', 'crit': 'Crítico'}


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize('NFKD', text.casefold())
    return ''.join(char for char in decomposed if not unicodedata.combining(char))


class DiagnosticReport(BaseModel):
    simbolo_identificado: str = Field(description='Nome ou descrição curta (uma frase) da luz de alerta identificada no painel')
    gravidade_urgencia: str = Field(description='Somente uma palavra: Baixo, Médio, Alto ou Crítico')
    significado_manual: str = Field(description='Significado do alerta com base no manual do veículo, em no máximo 3 frases')
    prognostico_contextual: str = Field(description='Análise integrando o relato do motorista (velocidade, clima, sons), em no máximo 3 frases')
    acoes_recomendadas: List[str] = Field(description='De 2 a 4 ações curtas no imperativo, a mais urgente primeiro')
    resumo_oficina: str = Field(description='Síntese técnica de no máximo 3 frases para a concessionária ou mecânico')

    @field_validator('gravidade_urgencia', mode='before')
    @classmethod
    def normalize_urgency(cls, value):
        """Reduz respostas como 'Alta - risco ao motor' a uma das quatro palavras padrão."""
        if not isinstance(value, str):
            return value
        text = _fold(value)
        if _fold(UNDETERMINED_URGENCY) in text:
            return UNDETERMINED_URGENCY
        for word in text.replace('-', ' ').replace(',', ' ').replace('.', ' ').split():
            for stem, level in _URGENCY_BY_STEM.items():
                if word.startswith(stem):
                    return level
        return UNDETERMINED_URGENCY
