# Detectores

Use `detect` para obter os resultados na ordem do texto. Os limites `start` e
`end` são índices de caracteres Python e formam um intervalo semiaberto.
O campo `value` contém a fatia original, incluindo a formatação interna.
`normalized` contém a representação canônica e `detector_id` identifica o
detector.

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
| CNPJ | Base de 12 dígitos na forma numérica ou 12 caracteres ASCII alfanuméricos na nova forma, seguida de 2 dígitos verificadores. Letras maiúsculas no resultado. |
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
caracteres de formatação invisíveis e seletores de variação. O sublinhado separa
palavras, como em `_123.456.789-09_` e `cpf_12345678909.pdf`. Um número ligado a
uma palavra por sublinhado precisa de rótulo, máscara usual ou dígitos
verificadores válidos, e uma placa precisa de rótulo. O rótulo pode vir colado ao número, como em
`CPF12345678909`. Em `entities`, um nome desconhecido causa `ValueError`. A função normalize
expõe o texto de busca e o mapa de posições usado por detect.

## Detecção por contexto

```python
from velado import Entity, detect

text = "Dra. Luísa, 42 anos de idade. Endereço: Travessa do Vento s/n."
assert [(item.entity, item.value) for item in detect(text)] == [
    (Entity.NAME, "Luísa"),
    (Entity.AGE, "42"),
    (Entity.ADDRESS, "Travessa do Vento s/n"),
]
```

| Entidade | Contexto e representação canônica | Confiança |
| --- | --- | --- |
| `NAME` | Prenome no vocabulário do IBGE com sobrenome conhecido ou indicação de pessoa. Com indicação de pessoa, também aceita um sobrenome do IBGE isolado, como `Leão`, e, após rótulo de campo (`Nome:`, `Paciente:`) ou tratamento, um termo capitalizado fora do vocabulário quando o nome também contém um prenome ou sobrenome do IBGE. Depois do início reconhecido, sobrenomes capitalizados fora do vocabulário permanecem no intervalo, exceto rótulos seguidos de `:` ou `=`, nomes de campo como `CPF` e `Telefone` e siglas após um nome em caixa mista. Outra palavra capitalizada logo após o nome, sem pontuação, pode entrar no intervalo. Reconhece partículas como `da`, `de`, `dos` e tratamentos como `Sr.` e `Dra.`. O intervalo começa no nome. NFC preserva acentos e maiúsculas. | 0,75 com sobrenome e capitalização, 0,85 para prenome isolado com indicação de pessoa, 0,95 para nome composto com essa indicação e 0,80 quando o primeiro termo não é prenome do IBGE. |
| `ADDRESS` | Tipo e nome de logradouro, com número, quilômetro ou `s/n`. Complemento, bairro, município/UF e CEP entram no mesmo intervalo quando reconhecidos. Também aceita logradouro parcial com rótulo de endereço. Preserva a grafia em NFC. | 0,70 com rótulo e logradouro, 0,85 com número ou `s/n`, 0,95 com bairro, município/UF ou CEP. |
| `BIRTH_DATE` | Rótulo como `nascimento` ou `nasceu em`, seguido de data com ano de quatro dígitos. A data deve existir no calendário gregoriano. Formato normalizado AAAA-MM-DD. | 0,97. |
| `AGE` | Rótulo `idade`, expressão `anos de idade` ou idade junto a uma indicação de pessoa. Valores inteiros de 0 a 130 anos. | 0,95 com rótulo e 0,85 com a expressão de idade. |
| `RG` | Rótulo como `RG` ou `registro geral`, seguido de 5 a 10 dígitos, incluindo o DV se presente, ou final `X` dentro do mesmo limite. Pode incluir prefixo de UF. Preserva zeros e letras maiúsculas. | 0,90. |
| `BANK_AGENCY` | `Agência` ou `Ag.` com 1 a 5 dígitos e DV opcional após hífen. Remove separadores e preserva zeros iniciais. | 0,90. |
| `BANK_ACCOUNT` | Rótulo de conta bancária ou `conta` como campo, em contexto de agência/banco ou seguido de número com DV aparente. De 4 a 20 dígitos de base, com DV opcional após hífen. Remove separadores e preserva zeros iniciais. | 0,90 com rótulo de campo ou contexto bancário e 0,85 com `conta` e DV aparente. |

A confiança contextual é uma pontuação de evidência, sem calibração estatística.
Em sobreposições, rótulos explícitos de identificadores determinísticos têm
precedência, com exceção do CEP de um endereço. Valores contextuais rotulados
de RG, agência, conta, idade e nascimento têm precedência sobre inferências
determinísticas por formato. Um endereço mantém seu CEP dentro do mesmo intervalo.
Passe `entities=[Entity.CEP]` para obter apenas os CEPs. Nomes e resultados do
modelo de NER disputam o mesmo intervalo por confiança e, em caso de empate,
por extensão e posição. Identificadores e endereços têm precedência sobre o NER.

### Vocabulário do IBGE

O arquivo distribuído contém os 1.200 prenomes e 1.500 sobrenomes mais
frequentes do ranking nacional do Censo Demográfico 2022. O script
`scripts/build_gazetteer.py` consulta as duas tabelas de frequência agregada,
ordena os termos e grava somente os termos individuais e suas categorias.
Execute o script com Python 3.11 ou superior na raiz do repositório. Use
`--check` para comparar a versão empacotada com a resposta atual da API.

Fonte e condições de reuso constam no aviso distribuído com o arquivo. O
Decreto 8.777/2016, arts. 2º III, 3º IV e 4º, permite o reuso dos dados abertos
federais com crédito à fonte. A API não informa um identificador de licença
específico para esses rankings. [IBGE, Nomes no Brasil](https://censo2022.ibge.gov.br/nomes/), [aviso do vocabulário](../src/velado/data/ibge_names.LICENSE.txt), [Decreto 8.777/2016](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2016/decreto/d8777.htm).

Os testes de regressão de nomes incluem 11 casos negativos com termos comuns,
municípios, marcas, sufixos empresariais, e-mail e falta de contexto. A lista
curada e as regras de contexto não retornam nomes nesses 11 casos.

### NER opcional

Passe `ner=` para fornecer um objeto compatível com `NERDetector`. O método
recebe o texto original e retorna `NERMatch` com entidade, confiança de 0 a 1
e índices de caracteres Python. Resultados fora de `entities` são descartados.
O adaptador `SpacyNER` aceita um pipeline carregado e mapeia `PER` e `PERSON`
para `NAME` por padrão. O extra `spacy` instala a dependência. Escolha e instale
o modelo português separado, por exemplo `pt_core_news_sm`, e passe o pipeline
carregado ao adaptador.

```python
from types import SimpleNamespace

from velado import Entity, detect
from velado.ner.spacy import SpacyNER


def model(text):
    assert text == "📄 Zorbélia"
    return SimpleNamespace(ents=[SimpleNamespace(start_char=2, end_char=10, label_="PER")])


[finding] = detect("📄 Zorbélia", ner=SpacyNER(model, confidence=0.8))
assert (finding.entity, finding.value, finding.detector_id) == (
    Entity.NAME,
    "Zorbélia",
    "ner.spacy",
)
```

## Linha de comando

`velado scan - --format json` lê da entrada padrão. Para ler de um arquivo,
substitua `-` pelo caminho. O formato padrão é `table`, com posição, entidade,
confiança e valor original entre aspas, usando escapes JSON para caracteres
de controle. O formato `json` emite um array de resultados com todos os campos
de `Finding`. Ambos processam UTF-8 estrito e preservam as posições do texto
incluindo as quebras de linha. Use `--entity` repetidamente para escolher
entidades e `--no-invalid` para omitir identificadores com falha de checksum.
O código de saída é `0` com ou sem resultados, `1` em caso de falha na leitura
ou na decodificação, e `2` para argumentos inválidos.

## Limitações conhecidas

- A análise usa apenas o conteúdo do texto. Existência, emissão, titularidade,
  entregabilidade e situação cadastral exigem fontes externas. UUIDs v4 podem
  representar outros identificadores além de chaves Pix.
- Os cálculos completos de CNH e PIS/PASEP/NIT/NIS usam referências públicas de
  implementação. As fontes oficiais consultadas especificam a estrutura, com
  detalhes insuficientes para confirmar todas as variações. Na CNH, as
  implementações públicas divergem no segundo dígito quando o primeiro resto
  é 10 (cerca de 2,4% das bases). Nesse caso o velado aceita os dígitos de
  qualquer das duas variantes, e os substitutos evitam essas bases.
- A tabela de cartões cobre prefixos comuns e pode divergir das atribuições dos
  emissores. Telefones de serviço, prefixos de operadora e números sem DDD
  ficam fora do padrão detectado.
- E-mails internacionalizados em Unicode, endereços de domínio simples, IPs
  com identificadores de zona e identificadores interrompidos por texto
  arbitrário ficam fora dos formatos suportados.
- Números sem rótulo e números próximos podem ter interpretações concorrentes.
  A pontuação e os limites entre palavras ajudam a escolher os intervalos.
  A [avaliação sintética](evaluation.md) mede precisão e revocação nesses cenários.
- Uma placa ou um CNPJ alfanumérico sem rótulo que se lê como palavras comuns e
  um número, como `dez 2023` ou `ISO 9001`, não é detectado. Uma placa real com
  essas letras precisa do rótulo `placa`. Do mesmo modo, `via` em minúsculas ou
  `TV` seguido de nome e número, como `via Dutra 100`, só vira endereço com
  rótulo, bairro, cidade ou CEP.
- Dois números unidos por hífen ou travessão sem espaços ficam sem detecção
  ou com intervalo incorreto. Nomes sem indicação de pessoa escritos só em
  maiúsculas também ficam de fora.
- O vocabulário finito pode omitir nomes raros ou estrangeiros. A lista curada
  cobre somente algumas palavras, cidades e marcas ambíguas. Endereços em formatos
  postais livres, idades em meses e datas de nascimento por extenso podem ficar
  sem detecção. A data de nascimento não é confrontada com a data atual.
- O RG estadual não tem dígito verificador universal. A análise não confirma
  emissão de RG, existência de logradouro ou CEP, nem dígitos verificadores de
  agência ou conta, que dependem da instituição.
- O adaptador NER usa a confiança escolhida pelo chamador e transmite todo o
  texto original ao pipeline fornecido. Os testes usam um modelo simulado.
  O comportamento, a privacidade e a cobertura de modelos externos dependem
  do pipeline. Tanto a API como a CLI devolvem os valores originais encontrados.
- Os testes de ReDoS usam entradas hostis limitadas e um prazo de segurança
  para o subprocesso. As comparações de vazão exigem `VELADO_BENCHMARK`.
  O tempo de execução em entradas arbitrárias permanece sem garantia.
