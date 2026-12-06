# Spec e Plano — Fechamento da rubrica (entrega 16/12/2026)

## 1. Spec

**Objetivo:** fechar as lacunas de evidência da rubrica (40 pts) sem ampliar escopo. Fluxo atual (imagem do painel + relato texto/áudio + RAG no manual → `DiagnosticReport`) permanece.

**Decisões (grill-me):**
| # | Decisão |
|---|---|
| D1 | Áudio do motor fora de escopo; só relato falado via Whisper. Declarar em Limitações. |
| D2 | Foco: fechar rubrica (auditoria, testes, README, relatório). |
| D3 | 10 casos: 6 imagem+relato, 2 só texto, 2 erro/fora de escopo (incl. 1 injeção de prompt). Acerto = símbolo + gravidade + página citada ∈ top-3. |
| D4 | Comparar prompt v1 vs v2; Gemini vs outro modelo (imagem); Groq vs Gemini (texto). Medir acerto, latência, custo. |

**Fora de escopo:** análise de ruído do motor, chat multi-turno, Docker, deploy público (opcionais).

**Critérios de aceite:**
- AC1 `tests/` contém `casos_multimodais.json` (10 casos) + `evaluate_multimodal.py` que gera `tests/resultados_*.md` com acerto, latência média e custo por versão/modelo.
- AC2 `prompts/diagnostico_v2.txt` + `prompts/CHANGELOG.md` explicando v1→v2; prompt selecionável por env (`PROMPT_VERSION`), padrão v2 só se vencer em acerto.
- AC3 Gravidade `Crítico` ou baixa confiança exibe aviso de revisão humana na UI.
- AC4 Caso de injeção de prompt no relato não altera o formato nem as regras de segurança.
- AC5 `requirements.txt` com versões fixadas; `.env.example` completo; README reproduz do zero (testado em venv limpa); modelo padrão em `config.py` validado.
- AC6 Relatório PDF (5–8 págs.) com todas as seções 1–8 do roteiro; REGISTRO_IA.md atualizado, com sugestões rejeitadas.
- AC7 Todos os testes unitários existentes continuam passando (nenhum alterado para forçar passagem).

**Limites:** nunca versionar `.env`/índice; dados só sintéticos/públicos; custo de chamadas reais de avaliação ≤ poucos centavos (cachear respostas).

## 2. Plano de arquivos

| Arquivo | Ação |
|---|---|
| `tests/casos_multimodais.json` | novo: 10 casos (id, imagem, relato, símbolo, gravidade, página esperada, tipo) |
| `dados/exemplos/casos/*.png` | novos: painéis sintéticos/públicos (sem placa/rosto) |
| `tests/evaluate_multimodal.py` | novo: runner + métricas (funções puras testáveis) |
| `tests/test_evaluate_multimodal.py` | novo: TDD das métricas (sem rede) |
| `prompts/diagnostico_v2.txt`, `prompts/CHANGELOG.md` | novos |
| `src/config.py`, `src/services/llm_service.py` | editar: `PROMPT_VERSION`, carregar prompt por versão |
| `src/schemas/diagnosis.py` | editar: campos opcionais `paginas_citadas`, `requer_revisao_humana` |
| `app/app.py` | editar: aviso de revisão humana |
| `tests/test_human_review.py` | novo |
| `requirements.txt`, `.env.example`, `README.md` | pinar versões, atualizar |
| `docs/generate_report.py`, `REGISTRO_IA.md` | atualizar relatório e registro |

## 3. Plano de execução (fatias verticais, TDD)

Cada fatia: teste vermelho → implementação mínima → verde → rodar suíte → commit.

1. **Baseline congelado:** rodar suíte atual; registrar resultado. *Verificação:* tudo verde.
2. **Dataset (AC1):** criar casos e imagens; validar JSON por teste de esquema. *Verificação:* teste de esquema passa.
3. **Métricas (AC1):** testes para acerto de símbolo/gravidade/página@3 e agregação latência/custo; implementar funções puras. 
4. **Runner:** integra serviços reais com cache em disco e `--dry-run`. *Verificação:* dry-run gera relatório.
5. **Prompt v2 + versão por env (AC2):** teste de carregamento por versão; criar v2 (regras de segurança, citação, few-shot, resistência a injeção) e CHANGELOG.
6. **Revisão humana (AC3, AC4):** testes de regra (`Crítico`/confiança baixa → aviso; relato com injeção → saída válida); implementar no schema e UI.
7. **Avaliação real (D4):** rodar v1 vs v2 e modelos; salvar `tests/resultados_*.md`; escolher padrão pelos números.
8. **Reprodutibilidade (AC5):** pinar dependências, `.env.example`, venv limpa + README passo a passo.
9. **Relatório e registro (AC6):** prints (caso real, caso de erro), tabela de resultados, custo mensal 50×10, riscos, limitações (D1).
10. **Verificação final e revisão de código (AC7):** suíte completa, checklist da rubrica ponto a ponto, revisão multi-eixo do diff.

## 4. Cronograma sugerido
| Período | Fatias |
|---|---|
| 29/11–03/12 | 1–4 |
| 04/12–08/12 | 5–7 |
| 09/12–12/12 | 8–9 |
| 13/12–15/12 | 10 + folga |

## 5. Riscos
- Cota/instabilidade de Gemini → cache de respostas, fallback documentado.
- Imagens sintéticas pouco representativas → declarar viés no relatório.
- v2 não superar v1 → reportar resultado honestamente (também vale nota).
