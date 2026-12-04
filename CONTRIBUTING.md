# Como contribuir

Trabalhe a partir de um checkout Git com Python 3.11 a 3.14 em um ambiente
virtual. Instale o projeto em modo editável com os extras `dev`, `crypto`,
`openai` e `anthropic`, passando `-e ".[dev,crypto,openai,anthropic]"` ao
`pip install` na raiz. Os testes do adaptador NER usam um modelo simulado.

## Mudanças e testes

- Consulte o [SPEC.md](SPEC.md) antes de alterar o comportamento. Explique
  mudanças de escopo ou desenho no próprio documento.
- Escreva o teste antes da implementação. Use vetores válidos e inválidos
  com resultados derivados de uma fonte independente. Cite a fonte ou
  registre o cálculo em comentário.
- Use apenas dados sintéticos. Monte chaves, tokens e outros valores com
  formato de credencial em tempo de execução, juntando seus fragmentos.
- Exercite cada propriedade de segurança com um caso adversarial e
  documente as limitações. Dê prazo e limite a saída de subprocessos.
  Comparações de tempo ficam no teste opcional da
  [avaliação](docs/evaluation.md#redos-e-vazão).
- Atualize os dois READMEs ou o guia afetado quando mudar um exemplo. A suíte
  executa os blocos Python e valida os comandos de instalação com pip e
  um remoto Git local. Preserve finais de linha LF e compatibilidade com
  Linux, Windows e macOS.

## Verificações locais

Defina `PYTHONWARNINGS=error` no ambiente. A partir da raiz, execute as
mesmas verificações da [CI](.github/workflows/ci.yml).

| Verificação | Comando |
| --- | --- |
| Lint | `python -m ruff check .` |
| Formatação | `python -m ruff format --check .` |
| Tipos | `python -m mypy --strict` |
| Testes e cobertura de linhas e ramos | `python -m pytest` |
| Limiares de avaliação | `python -m velado eval --check` |
| Distribuições locais | `python -m build` |
| Metadados das distribuições | `python -m twine check --strict dist/*` |

A CI cobre Python 3.11 e 3.14 em Linux, Windows e macOS, mais 3.12 e 3.13 em
Linux. A suíte exige cobertura de pelo menos 90%. Para relatar um problema de
segurança, omita dados pessoais e credenciais de relatos públicos. O build
gera artefatos locais para validação.
