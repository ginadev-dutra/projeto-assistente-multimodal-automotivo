from collections import deque
from typing import List

from src.schemas.diagnosis import DiagnosticReport

MAX_HISTORY_TURNS = 5
_MAX_FIELD_CHARS = 200


def _compact(text: str, limit: int = _MAX_FIELD_CHARS) -> str:
    clean = ' '.join((text or '').split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 3] + '...'


def append_turn(
    history: List[dict] | None,
    question: str,
    report: DiagnosticReport,
    max_turns: int = MAX_HISTORY_TURNS,
) -> List[dict]:
    """Adiciona uma interação compacta e descarta a mais antiga quando excede `max_turns`."""
    window = deque(history or [], maxlen=max_turns)
    window.append({
        'pergunta': _compact(question or 'Análise de imagem/áudio sem texto'),
        'simbolo': _compact(report.simbolo_identificado, 100),
        'gravidade': report.gravidade_urgencia,
        'paginas': list(report.paginas_citadas or []),
        'resumo': _compact(report.significado_manual, 180),
    })
    return list(window)


def format_history_for_prompt(history: List[dict] | None) -> str:
    if not history:
        return 'Nenhuma interação anterior nesta sessão.'
    lines = []
    for idx, turn in enumerate(history, start=1):
        pages = ', '.join(str(p) for p in turn.get('paginas') or []) or 'n/d'
        lines.append(
            f"Turno {idx}: Pergunta=\"{turn['pergunta']}\" | "
            f"Símbolo=\"{turn['simbolo']}\" | Gravidade={turn['gravidade']} | "
            f"Págs={pages} | Síntese=\"{turn['resumo']}\""
        )
    return '\n'.join(lines)


def format_history_for_ui(history: List[dict] | None, max_turns: int = MAX_HISTORY_TURNS) -> str:
    turns = history or []
    header = f"💬 **Histórico da sessão ({len(turns)}/{max_turns} interações):**"
    if not turns:
        return header + ' nenhuma interação registrada ainda.'
    items = [
        f"{idx}. **{turn['pergunta']}** → {turn['simbolo']} ({turn['gravidade']})"
        for idx, turn in enumerate(turns, start=1)
    ]
    return header + '\n' + '\n'.join(items)
