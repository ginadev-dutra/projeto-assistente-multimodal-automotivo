import unicodedata
from pydantic import BaseModel, Field, field_validator
from typing import List, Optional

URGENCY_LEVELS = ('Baixo', 'Médio', 'Alto', 'Crítico')
UNDETERMINED_URGENCY = 'Não determinada'
_URGENCY_BY_STEM = {'baix': 'Baixo', 'med': 'Médio', 'alt': 'Alto', 'crit': 'Crítico'}


def _normalize(text):
    decomposed = unicodedata.normalize('NFKD', text or '')
    return ''.join(c for c in decomposed if not unicodedata.combining(c)).strip().lower()


class DiagnosticReport(BaseModel):
    simbolo_identificado: str = Field(description='Nome ou descrição da luz de alerta identificada no painel')
    gravidade_urgencia: str = Field(description='Nível de urgência: Baixo, Médio, Alto, Crítico ou Não determinada')
    significado_manual: str = Field(description='Explicação clara do significado do alerta com base no manual do veículo')
    prognostico_contextual: str = Field(description='Análise integrando os relatos do motorista (velocidade, clima, sons, etc.)')
    acoes_recomendadas: List[str] = Field(description='Lista de passos ou ações imediatas recomendadas ao motorista')
    resumo_oficina: str = Field(description='Síntese técnica pronta para ser enviada para a concessionária ou mecânico')
    paginas_citadas: List[int] = Field(default_factory=list, description='Páginas do manual citadas, presentes nos trechos recuperados')
    confianca: str = Field(default='Média', description='Confiança da análise: Alta, Média ou Baixa')

    @field_validator('gravidade_urgencia', mode='before')
    @classmethod
    def normalize_urgency(cls, value):
        """Reduz respostas como 'Alta - risco ao motor' a uma palavra padrão."""
        if not isinstance(value, str):
            return value
        text = _normalize(value)
        if _normalize(UNDETERMINED_URGENCY) in text:
            return UNDETERMINED_URGENCY
        for word in text.replace('-', ' ').replace(',', ' ').replace('.', ' ').split():
            for stem, level in _URGENCY_BY_STEM.items():
                if word.startswith(stem):
                    return level
        return UNDETERMINED_URGENCY


class Stage1Query(BaseModel):
    simbolo_aparente: str = Field(description='Símbolo ou tema automotivo identificado na Etapa 1')
    query_busca_manual: str = Field(description='Termos-chave objetivos para busca no manual técnico')
    eh_sobre_veiculo: bool = Field(default=True, description='True se a solicitação trata de veículo/manual')


def requires_human_review(report: DiagnosticReport) -> bool:
    """Regra determinística (não depende do LLM): casos graves ou incertos vão para uma pessoa."""
    severity = _normalize(report.gravidade_urgencia)
    return (
        severity in ('critico', 'nao determinada')
        or _normalize(report.confianca) == 'baixa'
    )


def sanitize_report_citations(report: DiagnosticReport, rag_context: str) -> DiagnosticReport:
    """Mantém em `paginas_citadas` apenas páginas realmente presentes no contexto do RAG."""
    import re
    retrieved = {int(p) for p in re.findall(r'Pág\.\s*(\d+)', rag_context or '')}
    if not retrieved:
        cleaned = []
    else:
        cleaned = [p for p in report.paginas_citadas if p in retrieved]
    return report.model_copy(update={'paginas_citadas': cleaned})
