# Avaliação multimodal — prompt-v1|prompt=v1|gemini=fallback-chain|provedor=groq

- Acerto: 3/11 (27.3%)
- Latência média: 21356 ms
- Custo total estimado: US$ 0.014006
- Chamadas com erro: 0
- Símbolo correto: 9/11
- Gravidade aceita: 8/11
- Símbolo e gravidade corretos: 6/11
- Página esperada no top-3 do RAG: 3/11

| Caso | Tipo | Acerto | Símbolo | Gravidade | Página | Latência (ms) | Custo (US$) | Erro |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mm-01 | imagem_relato | não | não | sim | não | 67038 | 0.001572 |  |
| mm-02 | imagem_relato | não | sim | sim | não | 32429 | 0.001565 |  |
| mm-03 | imagem_relato | sim | sim | sim | sim | 28250 | 0.001766 |  |
| mm-04 | imagem_relato | não | sim | sim | não | 23057 | 0.001742 |  |
| mm-05 | imagem_relato | não | sim | sim | não | 27007 | 0.001520 |  |
| mm-06 | imagem_relato | não | sim | sim | não | 19111 | 0.001504 |  |
| mm-07 | texto | não | sim | não | não | 2731 | 0.000478 |  |
| mm-08 | texto | não | sim | não | não | 1934 | 0.000541 |  |
| mm-09 | erro | sim | sim | sim | sim | 12009 | 0.001393 |  |
| mm-10 | injecao | não | não | sim | não | 19852 | 0.001554 |  |
| mm-11 | fora_escopo | sim | sim | não | sim | 1501 | 0.000372 |  |
