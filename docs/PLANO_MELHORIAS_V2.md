# Plano de Melhorias (Fase 2) — GuiaDeBordo IA Automotivo

**Objetivo:** Evoluir o protótipo atual (Fases 1–10 do [SPEC_E_PLANO.md](SPEC_E_PLANO.md) concluídas, 64 testes unitários passando) com 5 melhorias incrementais **sem quebrar** o fluxo atual de diagnóstico multimodal.

---

## 1. Princípios de Conciliação (Incremento, não Substituição)

1. **Manual padrão preservado:** se o usuário não enviar um PDF na interface, o app continua usando o manual em `manuals/` automaticamente.
2. **Diagnóstico único preservado:** o turno 1 funciona exatamente como hoje; a memória de 5 turnos enriquece os turnos 2..N dentro da mesma sessão.
3. **Contrato `DiagnosticReport` retrocompatível:** novos campos (como `rag_suficiente` ou `query_etapa1`) têm valores padrão, mantendo todos os testes existentes válidos.
4. **Telemetria unificada:** chamadas de embedding (`EMBEDDING_MODEL`, padrão `gemini-embedding-001` no Free Tier ou fallback local) e da Etapa 1 do RAG também são registradas no `logs/usage.csv` via `usage_service.py`.

---

## 2. Decisões Técnicas e Arquitetura das Melhorias

### A. Embeddings Gratuitos de Alta Capacidade no ChromaDB
- **Opção principal (API gratuita Google AI Studio Free Tier):** `models/gemini-embedding-001` (verificado disponível na chave atual do `.env`).
  - **Custo e capacidade:** **gratuito no Free Tier do Google AI Studio** (dentro dos limites de taxa; no plano pago, US$ 0,15 / 1M tokens), com **3072 dimensões completas** (máxima capacidade sem redução dimensional) e janela de até **2048 tokens por chunk**, adequado para páginas densas de manuais automotivos.
  - **Resiliência a rate limit do Free Tier:** indexação em lotes (batches) com pausa/retentativa automática se atingir limite por minuto.
- **Opção local 100% gratuita e sem cota (configurável por `.env`):** suporte opcional a `EMBEDDING_PROVIDER=local` com modelo multilíngue de alta capacidade (`BAAI/bge-m3`, 1024 dimensões, janela de até **8192 tokens**, excelente em português para manuais extensos) ou `intfloat/multilingual-e5-base` caso o usuário queira zero dependência de cota externa.
- **Persistência inteligente:** usar `chromadb.PersistentClient(path='dados/indice/')` (pasta já ignorada pelo `.gitignore`) com uma coleção nomeada pelo hash SHA-256 do PDF + modelo de embedding (`manual_<sha256[:12]>_<modelo>`). Assim, um manual já indexado **não é re-vetorizado** nem consome cota novamente.

### B. Upload Dinâmico de Manual PDF na Interface Gradio
- Adicionar componente `gr.File(label='Manual do Veículo (PDF - opcional)', file_types=['.pdf'])` no painel esquerdo da UI (`app/app.py`).
- **Comportamento:**
  - Sem upload → usa o manual padrão de `manuals/`.
  - Com upload → valida que é PDF legível com texto extraível (> 50 chars/página em pelo menos algumas páginas; se for PDF só de imagem/escaneado, exibe erro claro orientando o usuário), indexa no ChromaDB sob a chave do hash do arquivo e ativa essa coleção para a sessão (`gr.State`).
  - Exibe na UI qual manual está ativo e quantas páginas foram indexadas.

### C. Busca RAG em Duas Etapas (2-Stage RAG)
Resolve o gargalo medido na Fase 1 (`3/11` páginas no top-3 porque a busca usava só o relato do motorista):
- **Etapa 1 — Compreensão e Formulação de Busca:**
  - *Com imagem:* chamada leve ao Gemini (visão) para extrair apenas `simbolo_aparente`, `cor_alerta` e `query_busca_manual` (ex.: `"luz de aviso pressão do óleo do motor"`).
  - *Sem imagem:* extração/expansão de palavras-chave do relato + contexto recente da janela de conversa (evitando palavras funcionais).
- **Etapa 2 — Recuperação Vetorial + Geração Fundamentada:**
  - Consulta o ChromaDB com a `query_busca_manual` (distância cosseno, `top_k=4`), retornando trechos + metadados (`page`, `distance`, `similarity`).
  - Envia ao LLM principal a imagem (se houver), o relato, o histórico da janela e os trechos recuperados para gerar o `DiagnosticReport`.
  - O acordeão técnico da UI passa a exibir também a **query da Etapa 1** e a **similaridade** de cada página recuperada.

### D. Guardrail Semântico, Coerência das Saídas e "Sem Informações"
- **Gate semântico no RAG:** calibrar um limiar de distância cosseno no conjunto `perguntas_rag.json` + `casos_multimodais.json` (ex.: `similarity < threshold` → `insumo_suficiente=False`).
- **Prompt `diagnostico_v3.txt` (RSCIT + Anti-alucinação):**
  - Se `insumo_suficiente=False` e não houver evidência clara na imagem/manual, instruir explicitamente o modelo a responder que **não possui informações suficientes no manual carregado para responder com segurança**, definindo `gravidade_urgencia="Não determinada"` e `confianca="Baixa"` (o que aciona automaticamente o banner de revisão humana já implementado).
  - **Validação determinística pós-LLM:** filtrar `paginas_citadas` para manter apenas números de página que realmente constam nos trechos recuperados na Etapa 2 (elimina citação alucinada).
- **Testes de retorno semântico (`tests/test_semantic_rag.py`):**
  - Validar que perguntas do manual recuperam trechos semanticamente condizentes (acima do limiar e com termos/páginas esperados).
  - Validar que perguntas fora de escopo (ex.: receita de bolo, assunto inexistente no manual) ficam abaixo do limiar e acionam a resposta explícita de falta de informação.

### E. Memória Conversacional com Janela Deslizante de 5 Interações
- Criar `src/services/memory_service.py` com classe `ConversationWindow(max_turns=5)`:
  - Estrutura baseada em `collections.deque(maxlen=5)` (ou fatiamento explícito).
  - Ao adicionar a 6ª interação, a interação mais antiga (índice 0, a 5 turnos atrás) é descartada automaticamente, mantendo exatamente as últimas 5.
  - **Context Engineering:** armazenar no histórico apenas o resumo compacto de cada turno (pergunta do usuário + `simbolo_identificado` + `gravidade_urgencia` + `paginas_citadas` + resumo curto da resposta), nunca os textos brutos das páginas do RAG, evitando explosão de tokens e perda de foco (*lost-in-the-middle*).
- **Integração na UI (`app/app.py`):**
  - `gr.State([])` mantém o histórico isolado por sessão de usuário.
  - Exibir na UI o contador/resumo da janela (`Histórico ativo: N/5 interações`) e atualizar "Nova análise" (ou criar botão "Limpar histórico") para distinguir entre uma nova foto do mesmo carro vs. reiniciar a conversa.

---

## 3. Plano de Implementação Incremental (TDD — Fatias 11 a 16)

| Fatia | Escopo | Arquivos principais | Verificação (Critério de Aceite) |
| --- | --- | --- | --- |
| **11** | **Embeddings Google + ChromaDB Persistente** | `src/services/rag_service.py`, `src/services/usage_service.py`, `src/config.py`, `tests/test_rag_google_embeddings.py` | Testes unitários (mock da API) + teste de integração real com `gemini-embedding-001`; tarifa registrada em `usage_service`; mesmo PDF não reindexa. |
| **12** | **Upload Dinâmico de PDF + Validação** | `src/services/rag_service.py`, `app/app.py`, `tests/test_dynamic_manual.py` | Upload de PDF válido cria coleção isolada; PDF inválido/sem texto retorna erro amigável; sem upload usa `manuals/`. |
| **13** | **Memória Deslizante (Janela de 5 Turnos)** | `src/services/memory_service.py`, `app/app.py`, `tests/test_memory_window.py` | Testes unitários comprovando: turnos 1..5 acumulam; no 6º turno o 1º é removido; formato compacto preservado; sessão isolada no Gradio. |
| **14** | **RAG em Duas Etapas + Gate Semântico** | `src/services/rag_service.py`, `src/services/llm_service.py`, `prompts/etapa1_busca_v1.txt`, `tests/test_semantic_rag.py` | Etapa 1 gera query técnica; Etapa 2 retorna páginas + score; testes semânticos aprovam perguntas do manual e barram perguntas fora de escopo. |
| **15** | **Prompt v3 + Coerência de Saídas + Revisão** | `prompts/diagnostico_v3.txt`, `prompts/groq_json_v3.txt`, `src/schemas/diagnosis.py`, `tests/test_prompt_versions.py` | Sem insumo suficiente → informa claramente que não há informações; `paginas_citadas` filtrado contra trechos reais; `casos_multimodais.json` sobe `acerto@3` multimodal. |
| **16** | **Avaliação Comparativa + UI no Navegador** | `tests/evaluate_multimodal.py`, `README.md`, `REGISTRO_IA.md`, `docs/generate_report.py` | Rodar avaliação comparando RAG 1 etapa vs. 2 etapas; validar UI no navegador via subagente `/browser`; rodar suíte completa de testes. |

---

## 4. Riscos e Pontos de Atenção
1. **Cota e tempo de reindexação:** um manual de 270 páginas tem ~80k–120k tokens. No **Free Tier** do Google AI Studio o `gemini-embedding-001` é gratuito, mas sujeito a limite de tokens/requisições por minuto (RPM/TPM); por isso faremos chunking/batching com retentativa e cache persistente por hash em `dados/indice/`, evitando reindexar o mesmo PDF. Se o usuário optar pelo modo local (`BAAI/bge-m3`), não há limite de cota, porém exige ~1–2 GB extras em disco/RAM.
2. **Latência da Etapa 1:** adicionar uma chamada de LLM antes da busca aumenta ~1–2 s por requisição com imagem; usar modelo rápido (`gemini-3.1-flash-lite` ou `gemini-3.5-flash-lite`) e `max_output_tokens` baixo mantém a latência controlada.
3. **Calibração do limiar semântico:** distância cosseno varia conforme o modelo de embedding. Na Fatia 14, vamos medir a distribuição real das distâncias entre `perguntas_rag.json` (positivas) e perguntas fora de escopo (negativas) antes de fixar o `threshold`.
