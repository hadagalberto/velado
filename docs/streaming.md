# Restauração em streaming

`restore(text, vault)` e `StreamingRestorer(vault)` usam as associações
disponíveis no início da restauração. Para streaming, chame `feed(chunk)`
para cada pedaço e `finish()` no fim. Um cofre expirado ou destruído impede
novas chamadas à restauração, inclusive em fluxos já abertos.

Tokens, nomes e demais substitutos aceitam mudanças de maiúsculas e
minúsculas e de acentos em letras pré-compostas, como `Mário` para o
substituto `Mario`. Qualquer caractere de espaço, inclusive uma quebra de
linha, corresponde a um espaço do substituto. CPF e telefone aceitam alterações de separadores e dígitos
decimais Unicode. Um telefone pode vir com ou sem o prefixo brasileiro.
Para conter o texto retido, essas variações são reconhecidas quando têm
até o mesmo comprimento do substituto publicado. Um prenome abreviado
restaura só o primeiro nome original. O nome completo tem preferência
quando os dois formam um prefixo válido. Substitutos em texto respeitam
limites de palavra, e o sublinhado conta como limite. Um token escrito em
Markdown com o sublinhado escapado, como `<<CPF\_1>>`, também é restaurado.
O delimitador dos tokens permite usá-los junto de
letras e outros tokens.

```python
from velado import SessionVault, StreamingRestorer, pseudonymize

vault = SessionVault()
assert pseudonymize("CPF 123.456.789-09", vault) == "CPF <<CPF_1>>"
stream = StreamingRestorer(vault)
assert stream.feed("Documento: <<cp") == "Documento: "
assert stream.buffered_characters == len("<<cp")
assert stream.feed("f_1>>.") == "123.456.789-09."
assert stream.buffered_characters == 0
assert stream.finish() == ""
```

O fluxo retém de uma chamada para a próxima no máximo o comprimento do
maior pseudônimo, mais uma barra invertida por sublinhado do token.
`buffered_characters` informa quantos caracteres de
entrada aguardam uma decisão naquele momento. O limite cobre esse trecho
pendente. O índice de aliases usa memória proporcional ao cofre, e cada
chamada ainda recebe e retorna strings completas.

Quando o início tem a forma de um objeto ou array JSON, a restauração
atua sobre aliases literais dentro de strings e escapa a substituição.
No modo automático, aliases fora de strings também são restaurados, sem
escape, porque um texto como `[1] ...` ou `[nota] ...` pode parecer JSON.
Esse modo mantém os acentos nos valores e escapa apenas o que a RFC exige.
Passe `json_strings=True` para escolher esse modo explicitamente, inclusive
para uma string JSON na raiz, ou `json_strings=False` para texto simples.
No modo explícito, somente o conteúdo de strings JSON é restaurado.
O mecanismo preserva os escapes existentes e não valida o documento inteiro.
Aliases representados total ou parcialmente por sequências de escape
JSON, como um delimitador escrito com `\u003c`, ficam fora da correspondência.
[RFC 8259, seção 7](https://www.rfc-editor.org/rfc/rfc8259.html#section-7).

```python
import json

from velado import SessionVault, pseudonymize, restore

vault = SessionVault()
assert pseudonymize("Idade: 42", vault) == "Idade: <<IDADE_1>>"
assert json.loads(restore('{"age":"<<idade_1>>"}', vault)) == {"age": "42"}
assert restore("[1] Idade: <<IDADE_1>>", vault) == "[1] Idade: 42"
```

## Limitações conhecidas

Substitutos curtos, como uma idade de dois dígitos, também correspondem a
ocorrências casuais do mesmo valor na resposta. Com o substituto `48`, a
frase "prazo de 48 horas" volta como "prazo de 42 horas". Prefira tokens
para idades, CEPs e outros valores curtos que serão restaurados.
Tokens com espaços internos (`<< CPF_1 >>`) ou com entidades HTML
(`&lt;&lt;CPF_1&gt;&gt;`) não são restaurados.
Referências só ao sobrenome, nomes em ordem invertida ("Souza, Ana"),
espaços duplicados dentro do nome e acentos escritos como marcas
combinantes separadas não são restaurados.

Aliases indicam a associação sem autenticar quem os escreveu. Um texto
que introduza um alias conhecido pode fazer a restauração revelar o
original. Cofres distintos podem atribuir o mesmo token a valores
diferentes. Um prenome isolado também pode ser uma ocorrência casual.
O aplicativo controla a escolha do cofre e o destino da saída restaurada.
