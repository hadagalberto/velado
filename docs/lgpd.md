# Pseudonimização e LGPD

## Pseudonimização

No contexto dos estudos em saúde pública, o art. 13, § 4º, da Lei nº
13.709/2018 define pseudonimização como um tratamento em que a associação
direta ou indireta com a pessoa depende de informação adicional. O controlador
mantém essa informação separada, em ambiente controlado e seguro. O art. 5º, I,
inclui dados sobre pessoas identificadas ou identificáveis na definição de dado
pessoal. Se o controlador consegue restabelecer essa associação com um cofre,
os dados pseudonimizados continuam sujeitos à LGPD. [Lei nº 13.709/2018, arts. 5º e 13](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm).

## Anonimização

Pelos incisos III e XI do art. 5º, a anonimização exige considerar os meios
técnicos razoáveis e disponíveis na ocasião do tratamento e a possibilidade de
associação direta ou indireta. O art. 12 exclui os dados anonimizados do
enquadramento como dados pessoais, salvo se a anonimização for revertida com
meios próprios ou puder ser revertida com esforço razoável. Seu § 1º considera
fatores objetivos, como custo, tempo e tecnologias disponíveis. A avaliação
depende do conjunto de dados e do contexto em que será usado ou compartilhado.
[Lei nº 13.709/2018, arts. 5º e 12](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm).

## Uso do velado

O velado substitui trechos que os detectores encontraram. Com tokens ou
substitutos, o aplicativo pode manter o cofre separado do texto enviado e
restaurar os originais no ambiente que controla. No exemplo sintético, o
campo idade é substituído, mas a informação clínica permanece no texto.

~~~python
from velado import SessionVault, pseudonymize, restore

# O rótulo "Idade" delimita o número. A condição clínica é texto livre.
vault = SessionVault()
source = "Idade: 42. Relato de bronquite."
assert pseudonymize(source, vault) == "Idade: <<IDADE_1>>. Relato de bronquite."
reply = "Idade informada: <<IDADE_1>>."
assert restore(reply, SessionVault()) == reply
assert restore(reply, vault) == "Idade informada: 42."
vault.destroy()
~~~

## Limitações conhecidas

- Identificadores fora da cobertura, dados sensíveis em texto livre e
  combinações de atributos podem deixar alguém identificável. Dados de
  saúde vinculados a uma pessoa são dados pessoais sensíveis nos termos do
  art. 5º, II. [Detectores](detectors.md), [art. 5º da LGPD](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm).
- Máscaras, hashes e redações dispensam o mapeamento reversível. A
  possibilidade de vincular registros, reconstruir valores ou identificar
  alguém pelo conteúdo restante precisa ser avaliada no contexto de uso.
  [Estratégias](strategies.md).
- A segurança depende do controle de acesso ao cofre, à chave e à saída
  restaurada. Cópias, logs e dados mantidos pelo provedor do modelo ficam
  fora do controle do velado. [Cofres](strategies.md#cofres), [integrações](integrations.md#limites).
- A conformidade depende da operação de tratamento. Finalidade,
  necessidade, base legal, retenção, transferências internacionais e
  medidas de segurança continuam a exigir avaliação própria. Este guia é
  informativo e não constitui aconselhamento jurídico.
  [Lei nº 13.709/2018, arts. 6º, 7º, 11, 15, 16, 33 e 46](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm).
