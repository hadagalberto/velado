# Detectores determinísticos

Use detect para obter os resultados na ordem do texto. Os limites start e end
são índices de caracteres Python e formam um intervalo semiaberto. O valor de
value é a fatia original, incluindo a formatação interna. O campo normalized
contém a representação canônica e detector_id identifica o detector.

~~~python
from velado import Entity, Span, detect

text = "CPF １２３.\u200b456.\n789-08"
[finding] = detect(text, entities=[Entity.CPF], invalid_confidence=0.2)
assert finding.span == Span(4, len(text))
assert finding.value == "１２３.\u200b456.\n789-08"
assert finding.normalized == "12345678908"
assert finding.confidence == 0.2
assert detect(text, entities=[Entity.CPF], report_invalid=False) == []
~~~

A confiança vale 1,0 quando a forma e os dígitos verificadores aplicáveis
conferem. Candidatos com falha de dígito verificador têm confiança 0,3 por padrão.
Rótulos e máscaras ajudam a resolver sobreposições. Empates na mesma extensão
podem produzir mais de um resultado, como PIS e RENAVAM com o mesmo cálculo.
Use entities para restringir a busca.

| Entidade | Forma e representação canônica |
| --- | --- |
| CPF, CNH, PIS/PASEP/NIT/NIS | 11 dígitos. A família PIS usa Entity.PIS. |
| CNPJ | 12 caracteres ASCII alfanuméricos e 2 dígitos verificadores. Letras maiúsculas no resultado. |
| Título de eleitor | 12 dígitos, com UF de 01 a 28. Um rótulo permite omitir zeros iniciais. |
| RENAVAM | 11 dígitos. A forma antiga de 9 dígitos recebe dois zeros iniciais. |
| CNS | 15 dígitos. Os prefixos 1 e 2 usam o sufixo de geração do SIB. Os prefixos 7, 8 e 9 usam a soma ponderada. |
| Cartão | PAN com Luhn e comprimento compatível com um prefixo da tabela local. |
| Pix EVP | UUID v4 com variante RFC e hífens, em minúsculas. |
| CEP | 8 dígitos, com ou sem hífen. |
| Telefone | DDD da Anatel, fixo de 8 dígitos ou móvel de 9 dígitos com prefixo compatível. Resultado em formato +55. |
| E-mail | Caixa SMTP ASCII com domínio pontuado ou literal IP. O domínio é convertido para minúsculas. |
| IP | IPv4 decimal ou IPv6 comprimido. IPv6 mapeado usa a parte IPv4 decimal. |
| Placa | Placa antiga LLLNNNN ou Mercosul LLLNLNN, em maiúsculas. |
| Boleto | 47 dígitos na cobrança, incluindo o formato ISPB, ou 48 na arrecadação. Verifica cada bloco e o dígito geral. |

Os detectores numéricos aceitam dígitos decimais Unicode, separadores de ponto,
hífen e barra, e quebras de linha entre dígitos. A normalização converte
caracteres ASCII de largura inteira, reúne espaços consecutivos e elimina
caracteres de formatação invisíveis e seletores de variação. A função normalize
expõe o texto de busca e o mapa de posições usado por detect.

## Limitações conhecidas

- A análise usa apenas o conteúdo do texto. Existência, emissão, titularidade,
  entregabilidade e situação cadastral exigem fontes externas. UUIDs v4 podem
  representar outros identificadores além de chaves Pix.
- Os cálculos completos de CNH e PIS/PASEP/NIT/NIS usam referências públicas de
  implementação. As fontes oficiais consultadas especificam a estrutura, com
  detalhes insuficientes para confirmar todas as variações. Na CNH, outras
  implementações divergem no ajuste do segundo dígito em casos raros.
- A tabela de cartões cobre prefixos comuns e pode divergir das atribuições dos
  emissores. Telefones de serviço, prefixos de operadora e números sem DDD
  ficam fora do padrão detectado.
- E-mails internacionalizados em Unicode, endereços de domínio simples, IPs
  com identificadores de zona e identificadores interrompidos por texto
  arbitrário ficam fora dos formatos suportados.
- Números sem rótulo e números próximos podem ter interpretações concorrentes.
  A pontuação e os limites entre palavras ajudam a escolher os intervalos.
  Métricas de precisão e revocação em documentos completos ainda não foram medidas.
- Os testes incluem entradas longas adversariais e um limite de tempo opcional
  via VELADO_BENCHMARK. A resistência a ReDoS em todo ambiente permanece sem
  uma garantia de tempo de execução.
