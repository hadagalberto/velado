# Estratégias de pseudonimização

`pseudonymize(text, vault)` reaproveita os detectores, incluindo valores com dígitos
verificadores inválidos. O padrão é `token`. Use `default` para mudar o padrão
e `strategies` para indicar exceções por entidade. Use `entities` para restringir a
detecção. Quando dois detectores indicam o mesmo trecho com a mesma evidência,
uma estratégia explícita tem preferência. Nos demais empates, vale a ordem
alfabética de `Entity.value`.

| Estratégia | Resultado | Restaurável |
| --- | --- | --- |
| `token` | Marcador como `<<CPF_1>>` com numeração da sessão | Sim |
| `surrogate` | Valor sintético no formato da entidade | Sim |
| `mask` | CPF como `***.456.789-**`. Em outras entidades, preserva sinais, espaços e os últimos quatro caracteres alfanuméricos de valores com pelo menos oito | Não |
| `hash` | `[TIPO:hex]`, com os primeiros 16 bytes (128 bits) de HMAC-SHA-256 | Não |
| `redact` | Rótulo como `[CPF]` | Não |

O HMAC usa a chave da sessão e a sequência UTF-8 formada por `hash`, um NUL,
`Entity.value`, outro NUL e o valor normalizado. A mesma chave e o mesmo valor
normalizado na mesma entidade produzem o mesmo hash. O cofre mantém a grafia
original de substituições reversíveis. Grafias distintas podem receber
pseudônimos distintos mesmo quando a forma normalizada coincide.

Os substitutos são derivados da chave e seguem os formatos e regras de
validação da biblioteca. CPF, CNPJ e telefone usam a apresentação
canônica. O telefone mantém o DDD e o primeiro dígito do assinante. Nomes
mantêm a quantidade de palavras e as partículas, como `da`. A classificação
para gênero gramatical usa as primeiras 600 linhas de cada ranking nacional
do Censo 2022, com evidência de pelo menos dez ocorrências em uma categoria
para cada ocorrência na outra. Sem evidência suficiente, usa o conjunto geral
de prenomes. Endereços sintéticos têm logradouro e número. [IBGE — Nomes no Brasil](https://censo2022.ibge.gov.br/nomes/).

Os aliases reversíveis são distintos dentro da sessão, inclusive os prenomes
usados na restauração. A comparação ignora maiúsculas, acentos e espaços,
como a restauração. Por isso, uma entrada posterior que contenha `José`
falha com `CollisionError` se um substituto anterior da sessão tiver o
prenome `Jose`. A geração evita valores originais detectados no texto
e aliases que já apareçam no texto de entrada. Se um alias já emitido colidir
com uma entrada posterior ou se faltarem valores distintos para a entidade,
a operação falha com `CollisionError`. A sessão conserva as associações
publicadas antes da falha.

```python
from velado import Entity, SessionVault, pseudonymize, restore

vault = SessionVault()
source = "CPF 123.456.789-09; Idade: 42"
result = pseudonymize(source, vault, strategies={Entity.AGE: "redact"})
assert result == "CPF <<CPF_1>>; Idade: [IDADE]"
assert restore(result, vault) == "CPF 123.456.789-09; Idade: [IDADE]"
```

## Cofres

`SessionVault` mantém as associações na memória. `EncryptedFileVault` requer
o extra `crypto`. Em um checkout, passe `".[crypto]"` ao `pip install`. O arquivo SQLite
contém o estado da sessão criptografado com AES-256-GCM. Cada gravação usa um
nonce aleatório de 96 bits. A autenticação inclui o nome do arquivo, que deve
ser preservado ao mover o cofre. Use `VELADO_VAULT_KEY` com 64 dígitos
hexadecimais ou passe `key_provider`, uma função que retorna 32 bytes de
uma fonte segura como um KMS. O cofre usa essa chave para proteger uma chave
de sessão aleatória que fica dentro do estado criptografado. [Documentação do AESGCM](https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM).

`ttl` é a duração em segundos, contada da criação da sessão. Leituras e
gravações posteriores conservam o prazo original. Um cofre expirado recusa a
restauração. `destroy()` encerra a sessão e remove a carga criptografada do
banco ativo, mantendo um marcador para que outras instâncias reconheçam a
destruição. Use `create=False` para abrir somente um cofre existente.
Em sistemas POSIX, um arquivo de cofre novo é criado com permissão `0600`,
e a CLI cria um diretório de cofres novo com `0700`. Arquivos e diretórios
existentes mantêm a permissão atual.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from velado import EncryptedFileVault, pseudonymize, restore


def fixture_key():
    return bytes(range(32))


with TemporaryDirectory() as folder:
    path = Path(folder) / "example.sqlite3"
    vault = EncryptedFileVault(path, key_provider=fixture_key, ttl=3600)
    assert pseudonymize("Idade: 42", vault) == "Idade: <<IDADE_1>>"
    reopened = EncryptedFileVault(path, key_provider=fixture_key, create=False)
    assert restore("<<IDADE_1>>", reopened) == "42"
    reopened.destroy()
```

## CLI

Os comandos leem arquivos UTF-8 ou a entrada padrão com `-`. Ambos requerem
`--session ID` e o extra `crypto`. O ID começa com letra minúscula ASCII ou
dígito e pode conter até 64 caracteres, incluindo `_` e `-`. Os cofres
ficam em `.velado` por padrão. Use `--vault-dir DIRETÓRIO` nos dois comandos
para selecionar outro local. Configure `VELADO_VAULT_KEY` antes de executar.

Em `pseudonymize`, repita `--strategy` para definir um padrão como
`--strategy token` ou uma exceção como `--strategy cpf=surrogate`.
`--ttl SEGUNDOS` define o prazo para um cofre novo. Em `restore`,
`--plain` força texto simples e `--json-strings` força restauração em
strings JSON.

`--jsonl` lê um objeto JSON por linha, com um campo `text` obrigatório
de tipo string. Os outros campos são copiados para a saída em JSON e
podem conter dados sensíveis. Cada registro é processado e gravado antes
de ler o próximo. Uma falha interrompe o processamento e preserva os
resultados e mapeamentos dos registros anteriores. Reinicie a partir da
linha indicada no diagnóstico.

```python
import json
from io import BytesIO, TextIOWrapper
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from velado._cli import main

with TemporaryDirectory() as folder:
    source = Path(folder) / "batch.jsonl"
    source.write_bytes(b'{"text":"Idade: 42", "id":1}\n')
    options = ["--session", "example", "--vault-dir", folder, "--jsonl"]
    with patch.dict("os.environ", {"VELADO_VAULT_KEY": bytes(range(32)).hex()}):
        with TextIOWrapper(BytesIO(), encoding="utf-8") as output, patch("sys.stdout", output):
            assert main(["pseudonymize", str(source), *options]) == 0
            output.flush()
            encoded = output.buffer.getvalue()
        assert json.loads(encoded) == {"text": "Idade: <<IDADE_1>>", "id": 1}
        source.write_bytes(encoded)
        with TextIOWrapper(BytesIO(), encoding="utf-8") as output, patch("sys.stdout", output):
            assert main(["restore", str(source), *options]) == 0
            output.flush()
            assert json.loads(output.buffer.getvalue()) == {"text": "Idade: 42", "id": 1}
```

| Código | Significado |
| --- | --- |
| `0` | Operação concluída, inclusive um texto sem mapeamentos |
| `1` | Falha de entrada, saída, configuração do cofre, expiração ou colisão |
| `2` | Argumentos inválidos |

## Limitações conhecidas

- A cobertura depende dos detectores. Um substituto com dígitos verificadores
  válidos pode coincidir com um cadastro real fora da entrada. Não envie
  substitutos para validação cadastral, discagem, cobrança ou pagamento.
- Máscaras mantêm parte da estrutura e podem revelar caracteres. Tokens,
  substitutos e hashes estáveis permitem correlacionar ocorrências. Um
  agente com a chave ou acesso a um oráculo de hash pode testar valores
  de um domínio pequeno.
- O cofre depende de um relógio confiável e de controle de acesso à chave e
  ao diretório. Cópias anteriores do arquivo, backups e alterações no relógio
  podem contornar a expiração ou a destruição. A destruição não prova
  apagamento forense ou limpeza de cópias na memória do processo.
- JSONL processa um registro de cada vez. A memória e o custo de
  criptografar o estado do cofre crescem com a quantidade de mapeamentos
  reversíveis na sessão.
