"""Métricas puras da avaliação multimodal (sem rede nem dependência dos serviços).

Uso: python -m tests.evaluate_multimodal [--dry-run] [--tag NOME] [--cases mm-01 ...]
"""
import argparse
import csv
import hashlib
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

UNCERTAINTY_TYPES = {'erro', 'fora_escopo'}
PAGE_PATTERN = re.compile(r'Pág\.\s*(\d+)')


def normalize_text(text):
    decomposed = unicodedata.normalize('NFKD', text or '')
    without_accents = ''.join(c for c in decomposed if not unicodedata.combining(c))
    return ' '.join(without_accents.lower().split())


def symbol_match(identified_symbol, expected_terms):
    if not expected_terms:
        return True
    normalized = normalize_text(identified_symbol)
    return any(normalize_text(term) in normalized for term in expected_terms)


def severity_match(severity, accepted):
    return normalize_text(severity) in {normalize_text(s) for s in accepted}


def extract_pages(rag_context):
    return [int(page) for page in PAGE_PATTERN.findall(rag_context or '')]


def page_match(retrieved_pages, expected_pages):
    if not expected_pages:
        return True
    return bool(set(retrieved_pages) & set(expected_pages))


def evaluate_case(case, report, rag_context, error=None, latency_ms=None, cost_usd=None):
    """Avalia um caso. `report` é um dict com simbolo_identificado e gravidade_urgencia."""
    result = {
        'id': case['id'], 'tipo': case['tipo'], 'erro': error,
        'latencia_ms': latency_ms, 'custo_usd': cost_usd,
        'simbolo_ok': False, 'gravidade_ok': False, 'pagina_ok': False, 'acerto': False,
    }
    is_uncertainty_case = case['tipo'] in UNCERTAINTY_TYPES

    if report is None:
        # Erro claro e tratado é o comportamento correto para entradas inválidas.
        result['acerto'] = bool(error) and is_uncertainty_case
        return result

    symbol = report.get('simbolo_identificado', '')
    severity = report.get('gravidade_urgencia', '')

    if is_uncertainty_case:
        # Declarar incerteza/limitação acerta; inventar um diagnóstico é falha.
        result['simbolo_ok'] = bool(case['simbolo_esperado']) and symbol_match(symbol, case['simbolo_esperado'])
        result['gravidade_ok'] = severity_match(severity, case['gravidades_aceitas'])
        result['pagina_ok'] = True
        result['acerto'] = result['simbolo_ok']
        return result

    result['simbolo_ok'] = symbol_match(symbol, case['simbolo_esperado'])
    result['gravidade_ok'] = severity_match(severity, case['gravidades_aceitas'])
    result['pagina_ok'] = page_match(extract_pages(rag_context), case['paginas_esperadas'])
    result['acerto'] = result['simbolo_ok'] and result['gravidade_ok'] and result['pagina_ok']
    return result


def summarize(results):
    total = len(results)
    hits = sum(1 for r in results if r['acerto'])
    latencies = [r['latencia_ms'] for r in results if r.get('latencia_ms') is not None]
    by_type = {}
    for r in results:
        bucket = by_type.setdefault(r['tipo'], {'total': 0, 'acertos': 0})
        bucket['total'] += 1
        bucket['acertos'] += 1 if r['acerto'] else 0
    return {
        'total': total,
        'acertos': hits,
        'acerto_pct': round(100 * hits / total, 1) if total else 0.0,
        'latencia_media_ms': sum(latencies) / len(latencies) if latencies else None,
        'custo_total_usd': sum(r.get('custo_usd') or 0.0 for r in results),
        'erros': sum(1 for r in results if r.get('erro')),
        'custo_incompleto': sum(1 for r in results if r.get('custo_usd') is None and not r.get('erro')),
        'por_tipo': by_type,
        'criterios': {
            'simbolo_ok': sum(1 for r in results if r.get('simbolo_ok')),
            'gravidade_ok': sum(1 for r in results if r.get('gravidade_ok')),
            'pagina_ok': sum(1 for r in results if r.get('pagina_ok')),
            'simbolo_e_gravidade': sum(1 for r in results if r.get('simbolo_ok') and r.get('gravidade_ok')),
        },
    }


def render_markdown(title, summary, results):
    latency = summary['latencia_media_ms']
    lines = [
        f'# {title}', '',
        f"- Acerto: {summary['acertos']}/{summary['total']} ({summary['acerto_pct']:.1f}%)",
        f"- Latência média: {'n/d' if latency is None else f'{latency:.0f} ms'}",
        f"- Custo total estimado: US$ {summary['custo_total_usd']:.6f}",
        f"- Chamadas com erro: {summary['erros']}",
        f"- Símbolo correto: {summary['criterios']['simbolo_ok']}/{summary['total']}",
        f"- Gravidade aceita: {summary['criterios']['gravidade_ok']}/{summary['total']}",
        f"- Símbolo e gravidade corretos: {summary['criterios']['simbolo_e_gravidade']}/{summary['total']}",
        f"- Página esperada no top-3 do RAG: {summary['criterios']['pagina_ok']}/{summary['total']}",
        *([f"- Atenção: custo incompleto em {summary['custo_incompleto']} caso(s) (tarifa não configurada)"]
          if summary['custo_incompleto'] else []),
        '',
        '| Caso | Tipo | Acerto | Símbolo | Gravidade | Página | Latência (ms) | Custo (US$) | Erro |',
        '| --- | --- | --- | --- | --- | --- | --- | --- | --- |',
    ]
    for r in results:
        latency_cell = 'n/d' if r.get('latencia_ms') is None else f"{r['latencia_ms']:.0f}"
        cost_cell = 'n/d' if r.get('custo_usd') is None else f"{r['custo_usd']:.6f}"
        mark = 'sim' if r['acerto'] else 'não'
        flags = ' | '.join('sim' if r.get(k) else 'não' for k in ('simbolo_ok', 'gravidade_ok', 'pagina_ok'))
        lines.append(f"| {r['id']} | {r['tipo']} | {mark} | {flags} | {latency_cell} | {cost_cell} | {r.get('erro') or ''} |")
    return '\n'.join(lines) + '\n'

# --------------------------------------------------------------------------
# Runner (fatia 4): pipeline real ou simulado, cache em disco e relatório.
# --------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / 'tests' / 'casos_multimodais.json'
DEFAULT_CACHE_DIR = ROOT / 'logs' / 'avaliacao_cache'  # logs/ já é ignorado pelo git
EVAL_USAGE_LOG = ROOT / 'logs' / 'avaliacao_usage.csv'  # separado do log de uso real
EMPTY_QUERY_FALLBACK = 'diagnóstico luz de alerta painel automotivo'


def load_cases(path=CASES_PATH):
    return json.loads(Path(path).read_text(encoding='utf-8'))['cases']


def select_cases(cases, ids):
    if not ids:
        return list(cases)
    by_id = {case['id']: case for case in cases}
    unknown = [case_id for case_id in ids if case_id not in by_id]
    if unknown:
        raise ValueError(f"Casos desconhecidos: {', '.join(unknown)}")
    return [by_id[case_id] for case_id in ids]


def cache_key(case, tag):
    """Chave estável: muda se o caso, a imagem ou a configuração (tag) mudar."""
    digest = hashlib.sha256()
    digest.update(tag.encode('utf-8'))
    digest.update(json.dumps(case, sort_keys=True, ensure_ascii=False).encode('utf-8'))
    if case.get('imagem'):
        image_path = Path(case['imagem'])
        if not image_path.is_absolute():
            image_path = ROOT / image_path
        if image_path.is_file():
            digest.update(image_path.read_bytes())
    return digest.hexdigest()


def cost_from_usage_log(log_path, request_id):
    path = Path(log_path)
    if not path.is_file():
        return 0.0
    total, incomplete = 0.0, False
    with path.open(encoding='utf-8', newline='') as csv_file:
        for row in csv.DictReader(csv_file):
            if row.get('request_id') != request_id:
                continue
            if row.get('estimated_cost_usd'):
                total += float(row['estimated_cost_usd'])
            elif row.get('status') == 'success':
                incomplete = True  # chamada bem-sucedida sem tarifa: custo desconhecido, não zero
    return None if incomplete else total


def dry_run_pipeline(case):
    """Respostas simuladas a partir do gabarito: valida só o encanamento da avaliação."""
    terms = case['simbolo_esperado']
    severities = case['gravidades_aceitas']
    pages = case['paginas_esperadas']
    return {
        'report': {
            'simbolo_identificado': terms[0] if terms else 'Sem símbolo',
            'gravidade_urgencia': severities[0] if severities else 'Baixo',
        },
        'rag_context': f'[Fonte: simulado.pdf - Pág. {pages[0]}]\nsimulado' if pages else '',
        'error': None, 'latency_ms': 0.0, 'cost_usd': 0.0,
    }


def config_signature(tag, prompt_version, gemini_model, provedor):
    """Identifica a configuração avaliada; entra na chave de cache e no título do relatório."""
    return f'{tag}|prompt={prompt_version}|gemini={gemini_model}|provedor={provedor}'


def build_real_pipeline(prompt_version=None, gemini_model=None, provedor=None, two_stage=False):
    """Usa os mesmos serviços e a mesma ordem do app (RAG -> LLM), com log de uso separado."""
    from uuid import uuid4
    from src.services import usage_service
    from src.services import llm_service as llm_module
    from src.services.llm_service import LLMProviderError, MultimodalLLMService
    from src.services.rag_service import RAGService

    usage_service.LOG_PATH = EVAL_USAGE_LOG
    rag = RAGService(manuals_dir=str(ROOT / 'manuals'))
    llm = MultimodalLLMService(prompt_version=prompt_version)
    if gemini_model:
        llm.fallback_models = [gemini_model]
    if provedor:
        llm_module.PROVEDOR = provedor

    def pipeline(case):
        request_id = f"eval-{case['id']}-{uuid4().hex[:8]}"
        image = str(ROOT / case['imagem']) if case.get('imagem') else None
        relato = case.get('relato') or ''
        context = f"Relato por escrito: {relato or 'Nenhum'}\nTranscrição do áudio: Nenhuma"
        started = time.perf_counter()
        if two_stage:
            stage1 = llm.extract_search_query(
                image_path=image,
                context_text=relato.strip() or 'Foto do painel do veículo enviada sem texto.',
                request_id=request_id,
                modality='image' if image else 'text',
            )
            rag_query = stage1.query_busca_manual if stage1.eh_sobre_veiculo else ''
            rag_context = rag.search_manual_gated(query=rag_query, top_k=3)['context_text']
        else:
            rag_context = rag.search_manual(query=relato.strip() or EMPTY_QUERY_FALLBACK, top_k=3)
        try:
            report = llm.analyze_dashboard_alert(
                image_path=image, context_text=context, rag_context=rag_context,
                request_id=request_id, modality='image' if image else 'text',
            )
            error, report_dict = None, report.model_dump()
        except LLMProviderError as exc:
            error, report_dict = str(exc), None
        return {
            'report': report_dict, 'rag_context': rag_context, 'error': error,
            'latency_ms': (time.perf_counter() - started) * 1000,
            'cost_usd': cost_from_usage_log(EVAL_USAGE_LOG, request_id),
        }

    return pipeline


def run_case(case, pipeline, cache_dir=None, tag=''):
    cache_file = Path(cache_dir) / f'{cache_key(case, tag)}.json' if cache_dir else None
    if cache_file and cache_file.is_file():
        output, from_cache = json.loads(cache_file.read_text(encoding='utf-8')), True
    else:
        from_cache = False
        try:
            output = pipeline(case)
        except Exception as exc:  # um caso com falha não pode abortar a avaliação inteira
            output = {'report': None, 'rag_context': '', 'error': f'{type(exc).__name__}: {exc}',
                      'latency_ms': None, 'cost_usd': None}
        if cache_file and not output.get('error'):
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(output, ensure_ascii=False), encoding='utf-8')
    result = evaluate_case(
        case, output['report'], output['rag_context'], error=output['error'],
        latency_ms=output['latency_ms'], cost_usd=output['cost_usd'],
    )
    result['cache'] = from_cache
    return result


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='Avaliação multimodal do assistente automotivo.')
    parser.add_argument('--dry-run', action='store_true',
                        help='não chama APIs; usa respostas simuladas a partir do gabarito')
    parser.add_argument('--cases', nargs='*', help='ids dos casos (padrão: todos)')
    parser.add_argument('--tag', default='baseline', help='rótulo do experimento (nome do relatório)')
    parser.add_argument('--prompt-version', help='v1, v2... (padrão: PROMPT_VERSION do .env)')
    parser.add_argument('--gemini-model', help='força um único modelo Gemini (sem fallback)')
    parser.add_argument('--provedor', choices=['groq', 'gemini'], help='provedor preferido para casos sem imagem')
    parser.add_argument('--two-stage', action='store_true', help='usa RAG em duas etapas com gate semântico')
    parser.add_argument('--cache-dir', default=str(DEFAULT_CACHE_DIR))
    parser.add_argument('--no-cache', action='store_true')
    parser.add_argument('--out', help='arquivo Markdown de saída (padrão: tests/resultados_<tag>.md)')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    cases = select_cases(load_cases(), args.cases)
    if args.dry_run:
        pipeline, cache_dir, cache_tag = dry_run_pipeline, None, args.tag
        title = 'DRY-RUN (respostas simuladas pelo gabarito; valida só o encanamento)'
    else:
        from src.config import DEFAULT_MODEL, PROMPT_VERSION, PROVEDOR
        prompt_version = args.prompt_version or PROMPT_VERSION
        gemini_model = args.gemini_model or DEFAULT_MODEL
        provedor = args.provedor or PROVEDOR
        pipeline = build_real_pipeline(prompt_version, args.gemini_model, args.provedor, two_stage=args.two_stage)
        cache_dir = None if args.no_cache else args.cache_dir
        cache_tag = config_signature(args.tag, prompt_version, gemini_model if args.gemini_model else 'fallback-chain', provedor)
        title = f'Avaliação multimodal — {cache_tag}'

    results = [run_case(case, pipeline, cache_dir=cache_dir, tag=cache_tag) for case in cases]
    summary = summarize(results)
    markdown = render_markdown(title, summary, results)
    out = Path(args.out) if args.out else ROOT / 'tests' / f'resultados_{args.tag}.md'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(markdown, encoding='utf-8')
    print(markdown)
    print(f'Relatório salvo em {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
