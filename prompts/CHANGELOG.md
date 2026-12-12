# Versões dos prompts

Selecione com a variável `PROMPT_VERSION` no `.env` (padrão `v1`). A versão padrão só é alterada depois de comparar os resultados em `tests/resultados_*.md`.

## v1 (`diagnostico_v1.txt`, `groq_json_v1.txt`)
Prompt inicial: papel de assistente de diagnóstico, manual como fonte principal, citar página, declarar incertezas e recomendar parar em caso de risco.

## v2 (`diagnostico_v2.txt`, `groq_json_v2.txt`)
O que mudou em relação à v1 e por quê:
| Mudança | Motivo |
| --- | --- |
| Regras de segurança explícitas por cor (vermelha/amarela) e primeira ação "parar o veículo" | v1 deixava a gravidade a critério do modelo |
| Seção "Entradas não confiáveis" | resistir a injeção de prompt no relato (caso mm-10) |
| Comportamento definido para imagem ilegível e pergunta fora do escopo | evitar diagnóstico inventado (casos mm-09 e mm-11) |
| Novos campos `paginas_citadas` e `confianca` | rastrear a fonte e alimentar a regra de revisão humana |
| Um exemplo (few-shot) | fixar formato e tom |

## v3 (`diagnostico_v3.txt`, `groq_json_v3.txt`) e `etapa1_busca_v1.txt`
O que mudou em relação à v2 e por quê:
| Mudança | Motivo |
| --- | --- |
| Integração com o **Gate Semântico** e resposta explícita de ausência de informação | evitar respostas forçadas quando o manual não tem insumo suficiente |
| Uso explícito do histórico recente (janela de até 5 turnos) | manter coerência em perguntas de acompanhamento sem inflar tokens |
| Regra estrita para `paginas_citadas` + validação determinística em Python | eliminar citação de páginas que não vieram no RAG |
| Prompt `etapa1_busca_v1.txt` para triagem na Etapa 1 do RAG | transformar foto/relato em query técnica objetiva antes da busca vetorial |

## v4 (`diagnostico_v4.txt`, `groq_json_v4.txt`)
Equalização com o comparativo mantendo todas as proteções da v3:
| Mudança | Motivo |
| --- | --- |
| Limite estrito de tamanho (≤3 frases por campo, 2–4 ações curtas no imperativo) | respostas mais diretas, menor latência e menor custo de tokens de saída |
| Proibição de copiar parágrafos do manual + regra "sem supor símbolo" quando não há imagem | evitar respostas verbosas ou alucinação visual em consultas puramente textuais |
| Mantidos Gate Semântico, janela de 5 turnos, anti-injeção e `paginas_citadas` | preservar qualidade, segurança e rastreabilidade |
