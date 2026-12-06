# Plano de Equalização e Otimização — Comparativo Master → Projeto Atual

## 1. Análise Comparativa Crítica

Comparação entre o projeto de referência (`Projeto Final comparativo master`) e o nosso projeto atual (`Projeto final`), ambos originados da mesma base (`3ec29f7`):

| Dimensão | Projeto Comparativo (`master`) | Nosso Projeto Atual | Decisão e Justificativa (Qualidade / Custo-Benefício) |
| --- | --- | --- | --- |
| **Embeddings & Persistência** | `FastEmbed` local (`paraphrase-multilingual-MiniLM-L12-v2`, 384 dims) em `dados/indice/chroma`. | `gemini-embedding-001` (Free Tier Google, 3072 dims, retry 429 + checkpoint por lote) em `dados/indice/`. | **Manter `gemini-embedding-001` + adotar limpeza de coleções antigas:** 3072 dims tem maior capacidade semântica para manuais extensos, custo gratuito no Free Tier e zero download pesado de modelo ONNX local (~470 MB). |
| **Recuperação RAG** | 1 etapa **híbrida** (Densa + `BM25Okapi` + RRF `k=60`) com filtro duplo de distância cosseno (`MAX_BEST_DISTANCE`, `MAX_ITEM_DISTANCE`). | **2 etapas** (Etapa 1 LLM extrai query da foto/relato → Etapa 2 Densa + Gate semântico `0.62`). | **Integrar ambos (RAG 2 Etapas Híbrido):** manter nossa Etapa 1 multimodal e evoluir a Etapa 2 para **Densa + BM25 + RRF (`k=60`, pool `20`)**, mantendo o gate semântico para que itens distantes não passem só pelo BM25. Une precisão em termos exatos (BM25) com compreensão visual e semântica. |
| **Seleção / Upload de Manual** | Subpastas `manuals/<veiculo>/*.pdf` (`polo`, `jeep`) + `Dropdown` na UI. | Upload dinâmico de PDF na UI (`gr.File`) + manual padrão em `manuals/`. | **Conciliar:** suportar subpastas por veículo (`os.walk`) **e** upload dinâmico na UI. Mover o bloco de **Manual do Veículo** para ser o **primeiro input no topo da interface**, deixando explícito que informar/enviar o manual melhora a precisão do diagnóstico. |
| **Provedor de Visão & Groq** | Fallback de visão para `qwen/qwen3.8-27b` (`GROQ_VISION_MODEL`), `reasoning_effort='low'` e `max_tokens=900` no `gpt-oss-20b`. | Visão só no Gemini; Groq atende apenas texto. | **Integrar do comparativo:** adiciona resiliência real para imagens quando o Gemini estiver lento/503 e evita JSON truncado no Groq Free Tier. |
| **Schema (`DiagnosticReport`)** | `@field_validator('gravidade_urgencia')` normalizando variantes (`"Alta..."` → `"Alto"`) + limites de concisão. | `paginas_citadas`, `confianca`, `requires_human_review`, `sanitize_report_citations`. | **Integrar ambos:** somar o validador determinístico de urgência aos nossos campos de auditoria e revisão humana. |
| **Prompts & Memória** | `v2` curto (máx. 3 frases, sem copiar parágrafos), sem memória de conversa. | `v3` com gate semântico ("Não tenho informações..."), anti-injeção e janela deslizante de 5 turnos (`memory_service.py`). | **Evoluir para `v4`:** combinar as regras de segurança, gate semântico e memória de 5 turnos do `v3` com a concisão de saída do comparativo. |
| **Avaliação e Testes** | 10 perguntas RAG texto + testes de schema/RAG/erro. | 11 casos multimodais (`evaluate_multimodal.py`) + 82 testes unitários. | **Manter e ampliar:** somar os testes de schema e busca híbrida à nossa suíte. |

---

## 2. Plano de Execução Incremental (TDD — Fatias 17 a 22)

| Fatia | Escopo | Critério de Aceite |
| --- | --- | --- |
| **17** | Validador de urgência em `DiagnosticReport` + Groq Vision fallback (`qwen/qwen3.8-27b`) + `reasoning_effort='low'`/`max_tokens=900` + tarifas em `usage_service.py` | Testes unitários validando normalização de urgência e envio de imagem ao Groq Vision quando Gemini falha. |
| **18** | RAG Híbrido (Densa + `rank-bm25` + RRF `k=60`, pool 20) + suporte multi-veículo (`os.walk`) + gate semântico + `rank-bm25` fixado em `requirements.txt` | Testes unitários validando ranking híbrido, filtro por veículo, limpeza de coleção e bloqueio semântico. |
| **19** | Prompts `v4` (`diagnostico_v4.txt`, `groq_json_v4.txt`) unindo concisão (≤3 frases, 2–4 ações) + gate semântico + memória 5 turnos | Testes validando regras do `v4` e retrocompatibilidade de `v1`/`v2`/`v3`. |
| **20** | Interface Gradio reordenada: bloco do manual (upload PDF + seletor de veículo quando aplicável + orientação clara) como **1ª caixa de input** no topo | Testes validando ordem de criação dos inputs na UI e handlers de upload/veículo. |
| **21** | Avaliação comparativa real (`--two-stage --prompt-version v4`) e validação visual no navegador (`/browser` se disponível) | Relatório `tests/resultados_rag-hibrido-2etapas-v4.md` gerado e comparado ao baseline. |
| **22** | Relatório final em Markdown (`docs/RELATORIO_EQUALIZACAO_E_MELHORIAS.md`), atualização de `README.md`, `REGISTRO_IA.md` e `docs/relatorio_desenvolvimento.pdf` | Suíte completa de testes verde, scan de segredos zerado e relatório salvo. |
