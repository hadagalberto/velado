# Restauração em streaming

`restore(text, vault)` e `StreamingRestorer(vault)` usam as associações
disponíveis no início da restauração. Para streaming, chame `feed(chunk)`
para cada pedaço e `finish()` no fim. Um cofre expirado ou destruído impede
novas chamadas à restauração, inclusive em fluxos já abertos.

Tokens, nomes e demais substitutos aceitam mudanças de maiúsculas e
minúsculas. CPF e telefone aceitam alterações de separadores e dígitos
decimais Unicode. Um telefone pode vir com ou sem o prefixo brasileiro.
Para conter o texto retido, essas variações são reconhecidas quando têm
até o mesmo comprimento do substituto publicado. Um prenome abreviado
restaura só o primeiro nome original. O nome completo tem preferência
quando os dois formam um prefixo válido. Substitutos em texto respeitam
limites de palavra. O delimitador dos tokens permite usá-los junto de
letras e outros tokens.

```python
from velado import SessionVault, StreamingRestorer, pseudonymize

vault = SessionVault()
assert pseudonymize("CPF 123.456.789-09", vault) == "CPF <<CPF_1>>"
stream = StreamingRestorer(vault)
assert stream.feed("Documento: <<cp") == "Documento: "
assert stream.feed("f_1>>.") == "123.456.789-09."
assert stream.finish() == ""
```

O fluxo retém de uma chamada para a próxima no máximo o comprimento do
maior pseudônimo. `buffered_characters` informa esse tamanho em
caracteres. O índice de aliases usa memória proporcional ao cofre.

Quando o início tem a forma de um objeto ou array JSON, a restauração
atua sobre aliases literais dentro de strings e escapa a substituição.
Passe `json_strings=True` para escolher esse modo explicitamente, inclusive
para uma string JSON na raiz, ou `json_strings=False` para texto simples.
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
```

Aliases indicam a associação sem autenticar quem os escreveu. Um texto
que introduza um alias conhecido pode fazer a restauração revelar o
original. Um prenome isolado também pode ser uma ocorrência casual.
Controle o destino da saída restaurada como faria com os dados originais.
