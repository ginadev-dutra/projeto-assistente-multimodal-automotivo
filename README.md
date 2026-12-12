# 🚘 Assistente Multimodal de Diagnóstico Automotivo com RAG - GuiaDeBordo IA Automotivo

Aplicação desenvolvida para o Trabalho Orientado da pós-graduação em **Desenvolvimento de Aplicações Interativas com LLMs Multimodais** (PUC Minas).

## 📌 Visão Geral da Solução
A aplicação combina Inteligência Artificial Multimodal (Visão + Áudio + Texto) e **RAG (Retrieval-Augmented Generation)** para interpretar avisos de painel automotivo a partir de fotos, analisar relatos em áudio do motorista (condições da pista, velocidade, ruídos) e consultar automaticamente o manual técnico do veículo.

### 🎯 Principais Funcionalidades
1. **Identificação Visual do Alerta:** Processamento de imagem do painel via LLM multimodal.
2. **Transcrição e Análise de Contexto:** Transcrição de áudio via Whisper (Groq) combinando relato contextual do usuário.
3. **RAG no Manual Técnico:** Ingestão de manuais em PDF, vetorização e busca semântica em banco vetorial (ChromaDB).
4. **Diagnóstico Estruturado:** Geração de JSON validado via Pydantic contendo gravidade, significado, prognóstico, ações imediatas e síntese para concessionária/oficina.
5. **Interface Web Interativa:** Desenvolvida em Gradio com suporte a upload de imagem, gravação de áudio e streaming de resultados.

---

## 🏗️ Estrutura do Projeto

```text
.
├── app/
│   └── app.py                  # Interface Gradio e orquestração do fluxo
├── src/
│   ├── config.py               # Configuração e variáveis de ambiente
│   ├── schemas/                # Modelos Pydantic
│   └── services/               # LLM, transcrição e RAG
├── prompts/                    # Prompts versionados
├── dados/
│   └── exemplos/
│       ├── perguntas_rag.json  # Casos de avaliação com respostas esperadas
│       ├── painel_sintetico.png
│       └── relato_sintetico.wav
├── manuals/                    # Manual PDF usado pelo RAG
├── tests/                      # Avaliação RAG, custos e fluxos de erro
├── docs/                       # Arquitetura, dados e documentação de custos
│   ├── architecture_and_data.md
│   ├── api_costs.md
│   ├── generate_report.py
│   ├── relatorio_desenvolvimento.pdf
│   ├── evidencias_caso_sintetico.png
│   └── evidencias_erro_gemini.png
├── .env.example                # Nomes das variáveis, sem segredos
├── REGISTRO_IA.md              # Registro transparente do uso de IA
├── requirements-report.txt     # Dependência opcional para gerar o PDF
└── requirements.txt
```

---

## ⚡ Como Rodar o Projeto no VS Code

### 1. Preparar o Ambiente Virtual (`venv`)
No terminal integrado do VSCode:
```bash
# Para criar o ambiente:
python -m venv .venv

# Para ativar no Windows (PowerShell):
.venv\Scripts\Activate.ps1

# Para desativar:
deactivate
# No Linux/macOS, ative com:
source .venv/bin/activate
```

### 2. Instalar as Dependências
```bash
pip install -r requirements.txt
```

### 3. Configurar as Variáveis de Ambiente
Copie `.env.example` para `.env` e preencha as chaves necessárias:

```env
GEMINI_API_KEY=sua_chave_gemini
GROQ_API_KEY=sua_chave_groq
PROVEDOR=groq
GEMINI_MODEL=gemini-3.8-flash
GROQ_MODEL=openai/gpt-oss-20b
PROMPT_VERSION=v4
GROQ_VISION_MODEL=qwen/qwen3.8-27b
EMBEDDING_PROVIDER=google
EMBEDDING_MODEL=gemini-embedding-001
CHROMA_PERSIST_DIR=dados/indice
RAG_MIN_SIMILARITY=0.62
```

O arquivo `.env` já está incluído no `.gitignore` e não deve ser enviado ao repositório.
Análises com imagem usam o Gemini, que recebe a foto. Consultas sem imagem usam o provedor definido em `PROVEDOR` e podem recorrer ao outro provedor se necessário.

### 4. Adicionar o Manual Técnico em PDF
Coloque o manual do veículo em PDF na pasta `manuals/`.

### 5. Executar a Aplicação
Na raiz do repositório, execute:

```bash
python -m app.app
```

Acesse a aplicação no navegador com o link que será fornecido no terminal. 

### Rodar com Docker

Com Docker e Docker Compose instalados, copie `.env.example` para `.env` se ainda não tiver um arquivo de configuração. Preencha as chaves do Gemini e do Groq para usar diagnóstico, busca com embeddings Google e transcrição. O Compose passa as chaves ao contêiner durante a execução.

```bash
docker compose up --build -d
```

Abra <http://localhost:7860>. Os volumes do Compose preservam o índice do ChromaDB, o cache de modelos de embeddings e os logs entre recriações do contêiner. Para acompanhar a inicialização, use `docker compose logs -f app`. Para parar a aplicação, use `docker compose down`.

### Rodar com um único arquivo Compose

1. Baixe apenas o [compose.standalone.yaml](./compose.standalone.yaml) para uma pasta em uma máquina com Docker e Docker Compose.
2. Para testar diagnósticos, abra o arquivo e substitua o valor de `GROQ_API_KEY` pela sua chave na cópia local. A chave do Gemini é opcional. A interface abre com os dois campos vazios.
3. Abra o terminal nessa pasta e execute:

   ```bash
   docker compose -f compose.standalone.yaml up -d --wait
   ```

Na primeira execução, o Compose baixa o código do GitHub e constrói a imagem. Quando o comando terminar, abra <http://localhost:7860>. Para parar a aplicação, execute `docker compose -f compose.standalone.yaml down`.

### Executar a avaliação de recuperação RAG
Com o ambiente virtual ativado, na raiz do projeto, compare a busca semântica atual, a expansão simples de consulta, BM25 e janelas de páginas:

```bash
python -m tests.evaluate_rag
```

### Prompts versionados
Os prompts ficam em `prompts/` (`diagnostico_v1` a `v4.txt`, `groq_json_v1` a `v4.txt` e `etapa1_busca_v1.txt`) e são escolhidos por `PROMPT_VERSION` (padrão `v4` na interface Gradio). O que mudou entre as versões está em [prompts/CHANGELOG.md](prompts/CHANGELOG.md).

### Upload dinâmico de manual, RAG híbrido em duas etapas e memória (janela de 5 turnos)
- **Manual como 1ª caixa da interface:** na interface Gradio, o envio de PDF e/ou filtro por veículo (`manuals/<veiculo>/`) aparecem logo no topo para orientar o diagnóstico desde o início. Se nada for enviado, o app usa o manual padrão em `manuals/`. O índice ChromaDB é persistido em `dados/indice/` por hash SHA-256 + modelo (`gemini-embedding-001`, gratuito no Free Tier do Google AI Studio).
- **RAG híbrido em 2 etapas + Gate semântico:** a Etapa 1 formula uma consulta técnica a partir da foto/relato; a Etapa 2 combina busca densa (`gemini-embedding-001`) + lexical (`BM25Okapi`) via RRF (`k=60`) e aplica `RAG_MIN_SIMILARITY` (`0.62`). Sem insumo suficiente, informa claramente que não possui informações no manual carregado.
- **Resiliência Groq Vision + Memória deslizante:** se o Gemini falhar em imagens, o app tenta fallback no Groq Vision (`qwen/qwen3.8-27b`). A sessão mantém um histórico compacto das últimas **5 interações** (`src/services/memory_service.py`), removendo a mais antiga ao entrar a 6ª.
- **Relatório comparativo de equalização:** detalhes das decisões técnicas e benchmarks em [docs/RELATORIO_EQUALIZACAO_E_MELHORIAS.md](docs/RELATORIO_EQUALIZACAO_E_MELHORIAS.md).

### Revisão humana
Quando a gravidade é `Crítico` ou `Não determinada`, ou a confiança da análise é `Baixa`, a interface exibe um aviso recomendando revisão humana. A regra é determinística e não depende do modelo (`src/schemas/diagnosis.py`).

### Avaliação multimodal (11 casos)
`tests/casos_multimodais.json` tem 11 casos (6 imagem+relato, 2 só texto, 1 imagem borrada, 1 injeção de prompt, 1 fora do escopo). As imagens são sintéticas e podem ser regeneradas com `python -m tests.gerar_imagens_casos`. Critério: símbolo esperado + gravidade aceita + página esperada entre as 3 recuperadas pelo RAG; nos casos de erro e fora do escopo, declarar incerteza.

```bash
# valida o encanamento sem chamar APIs
python -m tests.evaluate_multimodal --dry-run --out resultado_dry_run.md

# avaliação real (usa as chaves do .env; respostas ficam em cache em logs/avaliacao_cache)
python -m tests.evaluate_multimodal --tag prompt-v2 --prompt-version v2
python -m tests.evaluate_multimodal --tag modelo-x --prompt-version v2 --gemini-model gemini-3.5-flash-lite
python -m tests.evaluate_multimodal --tag provedor-gemini --prompt-version v2 --provedor gemini
python -m tests.evaluate_multimodal --two-stage --prompt-version v3 --gemini-model gemini-3.1-flash-lite --tag rag-2etapas-v3
python -m tests.evaluate_multimodal --two-stage --prompt-version v4 --gemini-model gemini-3.1-flash-lite --tag rag-hibrido-2etapas-v4
```

Os relatórios ficam em `tests/resultados_<tag>.md`, com acerto por critério, latência e custo. Resultados comparativos:
- **1 etapa (`v1` -> `v2`):** símbolo+gravidade corretos `6/11` -> `9/11`; página no top-3 `3/11` (gargalo da consulta só com o relato).
- **2 etapas + `gemini-embedding-001` + `v3` (`gemini-3.1-flash-lite`):** página no top-3 subiu para `11/11` (100%) e acerto total para `8/11` (72,7%), latência média `10,2 s`.
- **2 etapas Híbrido (Densa + BM25 + RRF) + `v4` (`gemini-3.1-flash-lite`):** manteve `8/11` (72,7%) com respostas concisas (≤ 3 frases), reduzindo a latência média para **`6,9 s`** e o custo total para **US$ 0,0195**; e o benchmark textual (`perguntas_rag.json`) atingiu **`10/10` (100%)**.

### Testes unitários
```bash
python -m unittest discover -s tests -p "test_*.py" -t .
```
Não chamam APIs. Foi verificado em um ambiente virtual novo, instalando só o `requirements.txt` (Python 3.14).

### Uso e estimativa de custos das APIs
As chamadas a Gemini, Groq e Whisper registram localmente tokens (quando informados), latência, modalidade e custo estimado em `logs/usage.csv`. O log não contém prompts nem conteúdo enviado pelo usuário e não é versionado.

Para estimar o cenário mensal de 50 usuários × 10 consultas/dia × 30 dias com base na mistura observada:

```bash
python -m tests.estimate_monthly_cost
```

Tarifas, fórmula, limitações e opções para alterar o cenário estão em [docs/api_costs.md](docs/api_costs.md). A estimativa exige registros representativos; valores desconhecidos não são tratados como custo zero.
Depois de gerar registros com análises representativas, rode o estimador; a aplicação não precisa permanecer aberta.

### Gerar o relatório PDF
O PDF entregue está em `docs/relatorio_desenvolvimento.pdf`. Para regenerá-lo no Windows, instale a dependência opcional e execute na raiz do projeto:

```powershell
pip install -r requirements-report.txt
python docs\generate_report.py
```

O gerador monta o relatório com as evidências locais em `docs/`; mantenha as imagens de evidência nesse diretório.

### Arquitetura, dados e contexto
O fluxo do app, a origem e a quantidade dos dados, os cuidados de privacidade/direitos de uso e a justificativa do RAG estão em [docs/architecture_and_data.md](docs/architecture_and_data.md). O manual utilizado é uma publicação oficial da Volkswagen; consulte as observações de direitos antes de redistribuí-lo.

O [relatório de desenvolvimento em PDF](docs/relatorio_desenvolvimento.pdf) e as [evidências da interface](docs/) foram preparados com testes controlados. As entradas de demonstração são sintéticas e estão identificadas como tal.

---

## 🏛️ Infraestrutura e Resiliência
- **Resiliência e Fallback:** Implementação de retentativas exponenciais em caso de oscilações de API.
- **Gestão de Custos:** Sistema de cache de requisições baseado no hash SHA-256 das entradas para evitar chamadas redundantes a APIs pagas.
- **Saídas Garantidas:** Utilização do Pydantic para garantir que o formato do relatório obedeça estritamente ao contrato de dados estabelecido.
