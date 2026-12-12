# Relatório de Equalização, Otimização RAG e Melhorias — GuiaDeBordo IA Automotivo

**Data:** 05/12/2026  
**Escopo:** Análise crítica comparativa entre a ramificação de referência (`Projeto Final comparativo master`) e o projeto atual (`Projeto final`), planejamento de integração não-excludente, execução incremental (Fatias 17–22) e verificação quantitativa dos ganhos.

---

## 1. Resumo Executivo

Ambos os projetos evoluíram a partir do mesmo commit base (`3ec29f7`) por caminhos complementares:
- O **projeto comparativo (`master`)** investiu em busca híbrida (Densa + BM25 + RRF), seletor de múltiplos veículos por subpasta em `manuals/`, fallback de visão no Groq (`qwen/qwen3.8-27b`), normalização determinística de urgência no schema Pydantic e prompts concisos.
- O **nosso projeto atual** já contava com `gemini-embedding-001` (Free Tier, 3072 dimensões) persistido por hash SHA-256 em `dados/indice/`, upload dinâmico de manual em PDF na UI, memória conversacional em janela deslizante de 5 turnos (`memory_service.py`), RAG em duas etapas com gate semântico calibrado, aviso determinístico de revisão humana e suíte de avaliação multimodal com 11 casos.

A estratégia adotada foi **integralizar o melhor das duas abordagens sem descartar nenhuma conquista anterior**, resultando em um sistema mais resiliente, conciso, auditável e com **10/10 (100%) no benchmark RAG textual (`perguntas_rag.json`)**.

---

## 2. Análise Comparativa e Decisões de Engenharia

| Dimensão | Comparativo (`master`) | Projeto Atual (antes) | Decisão Adotada e Justificativa (Qualidade / Custo-Benefício) |
| --- | --- | --- | --- |
| **Embeddings & Índice ChromaDB** | `FastEmbed` local (`paraphrase-multilingual-MiniLM-L12-v2`, 384 dims). | `gemini-embedding-001` (Free Tier Google, 3072 dims) com retry para 30k TPM e checkpoint por lote em `dados/indice/`. | **Mantido `gemini-embedding-001`:** 3072 dimensões entregaram 10/10 no benchmark RAG (contra 8/10 do embedding anterior), é gratuito no Free Tier e evita baixar ~470 MB de runtime ONNX local. |
| **Estratégia de Busca RAG** | 1 etapa híbrida (Densa + BM25 + RRF `k=60`) com filtro de distância. | 2 etapas Densa (Etapa 1 extrai query técnica da foto/relato → Etapa 2 busca vetorial + Gate semântico `0.62`). | **Integrados (RAG 2 Etapas Híbrido):** preservamos a Etapa 1 multimodal e evoluímos a Etapa 2 para **Densa + BM25 + RRF (`k=60`, pool `20`)** com desempate por similaridade/BM25 e guardrail semântico (impede trechos distantes de entrarem só por palavra-chave). |
| **Entrada / Seleção de Manual** | Subpastas `manuals/<veiculo>/*.pdf` (`polo`, `jeep`) + `Dropdown` na UI. | Upload dinâmico de PDF na UI (`gr.File`) + manual padrão em `manuals/`. | **Conciliados e priorizados na UI:** o `RAGService` descobre subpastas (`os.walk`) e aceita upload dinâmico de PDF. Na interface Gradio, a seção do **Manual do Veículo** passou a ser a **1ª caixa de input no topo**, com orientação clara de que informar/enviar o manual ajuda muito no diagnóstico correto. |
| **Provedor de Visão & Groq** | Fallback de visão para Groq (`qwen/qwen3.8-27b`), `reasoning_effort='low'` e `max_tokens=900`. | Visão só no Gemini; Groq só para texto. | **Integrado do comparativo:** `qwen/qwen3.8-27b` (verificado disponível na API Groq; US\$ 0,80/1M in, US\$ 4,00/1M out) atua como fallback de visão caso o Gemini falhe, e `reasoning_effort='low'` + `max_tokens=900` evitam truncamento JSON no `gpt-oss-20b`. |
| **Schema & Saídas** | `@field_validator` de `gravidade_urgencia` + respostas ≤ 3 frases. | `paginas_citadas`, `confianca`, `requires_human_review`, `sanitize_report_citations`. | **Integrados:** somamos a normalização determinística de urgência (`"Alta..."` → `"Alto"`) aos nossos campos de auditoria e filtro de páginas reais. |
| **Prompt & Context Engineering** | `v2` curto (máx. 3 frases, sem copiar parágrafos). | `v3` com gate semântico ("Não tenho informações..."), anti-injeção e janela de 5 turnos. | **Evoluído para `v4`:** combina a concisão do comparativo com todas as proteções, gate semântico e memória deslizante de 5 turnos do `v3`. |
| **Memória & Avaliação Multimodal** | Ausentes no comparativo. | Janela deslizante de 5 turnos (`deque(maxlen=5)`) + 11 casos multimodais (`evaluate_multimodal.py`). | **Mantidos integralmente** e ampliados com testes para o novo fluxo. |

---

## 3. O que Foi Planejado e Executado (Fatias 17 a 22)

1. **Fatia 17 — Schema e Resiliência Groq Vision:**
   - Adicionado `@field_validator('gravidade_urgencia', mode='before')` em `src/schemas/diagnosis.py`.
   - Adicionado `GROQ_VISION_MODEL` (`qwen/qwen3.8-27b`) em `src/config.py`, tarifas em `src/services/usage_service.py` e fallback visual em `src/services/llm_service.py` com `reasoning_effort='low'` e `max_tokens=900`.
2. **Fatia 18 — RAG Híbrido + Multi-veículo:**
   - Instalado e fixado `rank-bm25==0.2.2` em `requirements.txt`.
   - `src/services/rag_service.py` passou a suportar subpastas por veículo (`_pdf_files`, `list_vehicles`), busca híbrida Densa + `BM25Okapi` + RRF (`k=60`, pool `20`), guardrail semântico e proteção contra **query vazia** (bug descoberto em teste real no caso `mm-11`, corrigido via TDD para não enviar string vazia ao `gemini-embedding-001`).
3. **Fatia 19 — Prompt `v4` (`diagnostico_v4.txt` e `groq_json_v4.txt`):**
   - Aplicadas regras de concisão (≤ 3 frases por seção, 2–4 ações no imperativo, resumo sem copiar trechos) somadas ao Gate Semântico, defesa contra injeção de prompt, janela de 5 turnos e instrução explícita *"sem supor símbolo"* quando não há imagem.
4. **Fatia 20 — Reordenação da Interface Gradio (`app/app.py`):**
   - A seção **1️⃣ Manual do Veículo (Base do Diagnóstico)** foi movida para o **topo da coluna de inputs**, antes de foto, áudio e texto, deixando explícito que informar/enviar o manual em PDF melhora a assertividade do diagnóstico, acompanhada do seletor de veículo e do status do manual ativo.
5. **Fatia 21 — Avaliação Quantitativa Real:**
   - **Benchmark RAG textual (`perguntas_rag.json`, 10 casos):** subiu de **8/10 (80%)** (embedding anterior) para **10/10 (100%)** em ambos os modos (`semântica` e `híbrida` com `gemini-embedding-001`), resolvendo definitivamente os antigos erros `rag-09` (pág. 195 em #1) e `rag-10` (pág. 197 em #1).
   - **Avaliação Multimodal (`evaluate_multimodal.py`, 11 casos reais):**

| Configuração | Símbolo | Gravidade | Página no Top-3 | Acerto Total | Latência Média | Custo Total |
| --- | --- | --- | --- | --- | --- | --- |
| Prompt `v1` (1 etapa) | 9/11 | 8/11 | 3/11 (27,3%) | 3/11 (27,3%) | 21,4 s | US\$ 0,0140 |
| Prompt `v2` (1 etapa) | 9/11 | 11/11 | 3/11 (27,3%) | 3/11 (27,3%) | 19,0 s | US\$ 0,0167 |
| Prompt `v3` + RAG 2 etapas (`3.1-flash-lite`) | 9/11 | 10/11 | 11/11 (100,0%) | 8/11 (72,7%) | 10,2 s | US\$ 0,0208 |
| **Prompt `v4` + RAG 2 etapas Híbrido (`3.1-flash-lite`)** | **9/11** | **10/11** | **10/11 (90,9%)** | **8/11 (72,7%)** | **6,9 s** | **US\$ 0,0195** |

   - **Valor agregado pela `v4`:** manteve o mesmo índice de acerto real da `v3` (`8/11`, com 6/6 casos de imagem+relato e injeção `mm-10` corretos e 0 erros de API), reduzindo a **latência média de 10,2 s para 6,9 s (-32%)** e o **custo total de US\$ 0,0208 para US\$ 0,0195** devido às saídas concisas.
   - *Nota sobre casos não pontuados:* `mm-09` (imagem borrada) e `mm-11` (fora do escopo) executaram o comportamento seguro esperado (*"Informação não localizada no manual"* / *"Não determinada"*), não pontuando apenas por diferença lexical frente ao léxico do gabarito anterior (`"não identificado"`).
6. **Fatia 22 — Documentação, Verificação e Integridade:**
   - O projeto comparativo (`Projeto Final comparativo master`) permaneceu **100% intocado**.
   - Suíte completa com **93 testes unitários** aprovada sem chamadas de rede; `--dry-run` `11/11`; scan de segredos zerado (`[]`).

---

## 4. Como Executar e Validar Localmente

```powershell
.venv\Scripts\Activate.ps1
python -m app.app
```
Acesse `http://127.0.0.1:7860/` no navegador. O bloco **1️⃣ Manual do Veículo** aparecerá no topo da tela para envio opcional de PDF ou seleção do manual padrão, seguido por foto, áudio, texto e o histórico deslizante de até 5 interações.
