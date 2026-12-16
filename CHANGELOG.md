# Histórico de mudanças

## 0.1.0 · Em desenvolvimento

- Detecção de identificadores brasileiros com normalização Unicode e
  posições no texto original. Regras contextuais para nomes, endereços,
  nascimento, idade, RG e dados bancários, com adaptador opcional para NER.
- Cinco estratégias por entidade, cofre em memória ou persistente com
  criptografia, prazo de expiração e restauração de texto e streaming.
- CLI para detecção, pseudonimização, restauração e avaliação, com JSONL
  para pseudonimização e restauração em lote.
- Adaptadores OpenAI Chat Completions e Anthropic Messages, com clientes
  síncronos e assíncronos, streaming e chamadas de ferramentas.
- Corpus sintético com métricas e limiares por entidade na CI.
- READMEs em português e inglês com instalação via Git e exemplos
  executados pela suíte. Guias de detecção, estratégias, streaming,
  integrações, avaliação e LGPD.
- Revisão de 2026-12 ([relatório](docs/REVIEW-2026-12.md)): restauração
  fora de strings no modo JSON automático, substitutos de nome restaurados
  com acentos e quebras de linha, nomes com sobrenomes fora do vocabulário,
  CNH com as duas variantes públicas do segundo dígito e cofres criados com
  permissão restrita em POSIX.
- Versões mínimas dos extras sem alertas de segurança conhecidos:
  `cryptography>=50` (OpenSSL embutido nas wheels) e `pydantic>=2.4`
  (CVE-2024-3772), com teste que impede regressão.
