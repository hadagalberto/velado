import os
from time import perf_counter

import pytest

from velado import Entity, detect


@pytest.mark.parametrize(
    ("prefix", "value", "suffix", "canonical", "score"),
    [
        ("📄 Paciente: Dra. ", "Joa\u0303o\u200b da Cunha", "; retorno", "João da Cunha", 0.95),
        ("A cliente ", "maria dos santos", " pediu ajuda.", "maria dos santos", 0.95),
        ("", "Ana de Souza", " ligou.", "Ana de Souza", 0.75),
        ("Segue com o Sr. ", "Paulo", ".", "Paulo", 0.85),
        ("Nome completo: ", "ANA COSTA", ", Idade: 32", "ANA COSTA", 0.95),
        ("Nome: ", "Rosa", ".", "Rosa", 0.85),
        ("", "Maria D'Ávila", ".", "Maria D'Ávila", 0.75),
        ("Paciente: ", "Luísa", " de novo", "Luísa", 0.85),
    ],
)
def test_names(prefix: str, value: str, suffix: str, canonical: str, score: float) -> None:
    # Synthetic combinations of common IBGE tokens. The context marker and
    # incomplete particle ('de novo') are prose, outside the name interval.
    [finding] = detect(prefix + value + suffix, entities=[Entity.NAME])
    assert (finding.start, finding.end, finding.value) == (len(prefix), len(prefix + value), value)
    assert (finding.normalized, finding.confidence) == (canonical, score)


@pytest.mark.parametrize(
    "text",
    [
        "Rosa, Luz e Leão são substantivos.",
        "São Paulo, Rio de Janeiro, Belo Horizonte e Porto Alegre.",
        "Santa Maria, Santa Rosa e João Pessoa.",
        "Cidade: Paulo Silva; Empresa: Ana Souza.",
        "João Silva Ltda; Casas Bahia; Natura; Banco do Brasil.",
        "Cliente: Santa Maria é o nome da marca.",
        "Cliente Solicitou Atendimento. Nome da empresa: Natura.",
        "Cliente: Ana@EXAMPLE.COM; usuário João.Silva@example.net.",
        "Paulo; Maria da; ANA COSTA; bom dia, ana costa.",
        "Marca: Rosa da Cunha; Marca: Luz; Marca: Leão; Magazine Luiza.",
        "Empresa: Ana Maria da Cunha.",
    ],
)
def test_name_stop_cases(text: str) -> None:
    assert detect(text, entities=[Entity.NAME]) == []


@pytest.mark.parametrize(
    ("prefix", "value", "suffix", "canonical", "score"),
    [
        (
            "Destino: ",
            "Rua das Nuvens, nº 17, ap. 4, Bairro Vapor, Vila Fictícia/SC, CEP 98\u200b765-432",
            "; CPF: 123.456.789-09",
            "Rua das Nuvens, nº 17, ap. 4, Bairro Vapor, Vila Fictícia/SC, CEP 98765-432",
            0.95,
        ),
        ("", "Av. dos Estilhaços 42", ", ligue amanhã.", "Av. dos Estilhaços 42", 0.85),
        ("", "Rua Dr. Vento Lunar, 5", ".", "Rua Dr. Vento Lunar, 5", 0.85),
        ("", "Travessa do Vento s/n", ".", "Travessa do Vento s/n", 0.85),
        ("", "Rodovia BR-999, km 12", ".", "Rodovia BR-999, km 12", 0.85),
        ("Endereço: ", "Alameda das Neblinas", ".", "Alameda das Neblinas", 0.7),
        (
            "",
            "Rua das Brumas\r\n17\nBloco B\nVila Fictícia - AM\n98765-432",
            ".",
            "Rua das Brumas 17 Bloco B Vila Fictícia - AM 98765-432",
            0.95,
        ),
        (
            "",
            "R. 7, 2, Vapor, Vila Fictícia - SC",
            ", reunião.",
            "R. 7, 2, Vapor, Vila Fictícia - SC",
            0.95,
        ),
        (
            "",
            "Rua 25 de Inventembro, 19 - Vapor - Vila Fictícia (SC)",
            ".",
            "Rua 25 de Inventembro, 19 - Vapor - Vila Fictícia (SC)",
            0.95,
        ),
        (
            "",
            "Praça Inventada, 41, complemento: ap. 3, fundos, CEP: 98765-432, Vila Fictícia/PB",
            ".",
            "Praça Inventada, 41, complemento: ap. 3, fundos, CEP: 98765-432, Vila Fictícia/PB",
            0.95,
        ),
        (
            "",
            "Rua das Brumas, 12, Cidade: Vila Fictícia, UF: SC",
            ".",
            "Rua das Brumas, 12, Cidade: Vila Fictícia, UF: SC",
            0.95,
        ),
        (
            "",
            "Rua das Brumas 12, CEP ９8 765-4 32",
            ".",
            "Rua das Brumas 12, CEP 98 765-4 32",
            0.95,
        ),
    ],
)
def test_addresses(prefix: str, value: str, suffix: str, canonical: str, score: float) -> None:
    # Correios' Guia de Endereçamento describes the fields, including s/n.
    # https://www.correios.com.br/enviar/precisa-de-ajuda/guia-de-enderecamento/guia-de-enderecamento
    [finding] = detect(prefix + value + suffix, entities=[Entity.ADDRESS])
    assert (finding.start, finding.end, finding.value) == (len(prefix), len(prefix + value), value)
    assert finding.normalized == canonical
    assert finding.confidence == score


@pytest.mark.parametrize(
    "text",
    [
        "A rua está fechada há 2 dias.",
        "Av. foi mencionada no relatório 5 vezes.",
        "Rodovia em obras, 200 pessoas.",
        "Rua das Brumas, 12345678909",
        "Rua das Brumas",
    ],
)
def test_address_near_misses(text: str) -> None:
    assert detect(text, entities=[Entity.ADDRESS]) == []


@pytest.mark.parametrize(
    ("entity", "prefix", "display", "suffix", "canonical"),
    [
        # Gregorian leap-year rule: divisible by 400, or by 4 and not by 100.
        # https://docs.python.org/3/library/datetime.html#datetime.date
        (Entity.BIRTH_DATE, "Data de nascimento: ", "２９ / ٠٢/ 2000", ".", "2000-02-29"),
        (Entity.BIRTH_DATE, "Nascida em ", "2004-02-29", ";", "2004-02-29"),
        (Entity.BIRTH_DATE, "Nascimento: ", "1.2.2001", ".", "2001-02-01"),
        (Entity.BIRTH_DATE, "Data de nasc.: ", "1/2/2001", ".", "2001-02-01"),
        (Entity.AGE, "Idade: ", "０３", " anos", "3"),
        (Entity.AGE, "Pessoa com ", "112", " anos de idade.", "112"),
        (Entity.AGE, "Paciente Ana, ", "42", " anos, retorno.", "42"),
        (Entity.AGE, "Idade de ", "0", " anos.", "0"),
        # Legacy RG is issued by the states. The CIN uses the CPF under art. 3.
        # https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2022/decreto/d10977.htm
        (Entity.RG, "RG nº ", "12.345.678 - x", " SSP/SP", "12345678X"),
        (Entity.RG, "Registro Geral: ", "MG-001.234.567", ";", "MG001234567"),
        (Entity.RG, "RG: ", "０ 1 2 3\n4 5 6", ".", "0123456"),
        # BCB SVR file layout gives accounts with a DV when one exists.
        # https://www.bcb.gov.br/content/estabilidadefinanceira/Documents/Leiaute_de_documentos/Informa%C3%A7%C3%B5es%20arquivos%20SVR.pdf#page=10
        (Entity.BANK_AGENCY, "Agência: ", "０１２３-X", ";", "0123X"),
        (Entity.BANK_AGENCY, "Ag. ", "0123", ", conta: 45678-9", "0123"),
        (Entity.BANK_ACCOUNT, "Conta-corrente: ", "００.123-4", ".", "001234"),
        (Entity.BANK_ACCOUNT, "Agência 1234 e conta ", "01234567-X", ".", "01234567X"),
        (Entity.BANK_ACCOUNT, "C/C ", "12345-6", ".", "123456"),
        (Entity.BANK_ACCOUNT, "Conta ", "000123-4", ".", "0001234"),
        (Entity.BANK_AGENCY, "Agência ", "0001", " / Conta 000123-4", "0001"),
    ],
)
def test_contextual_values(
    entity: Entity, prefix: str, display: str, suffix: str, canonical: str
) -> None:
    prefix = "📄 " + prefix
    [finding] = detect(prefix + display + suffix, entities=[entity], report_invalid=False)
    assert (finding.start, finding.end, finding.value) == (
        len(prefix),
        len(prefix + display),
        display,
    )
    assert finding.normalized == canonical
    assert 0.7 <= finding.confidence < 1.0


@pytest.mark.parametrize(
    ("entity", "text"),
    [
        (Entity.BIRTH_DATE, "Emissão: 29/02/2000; visita: 01/05/2025"),
        (Entity.BIRTH_DATE, "Data de nascimento: 29/02/1900; nasceu em 31/04/2004"),
        (Entity.BIRTH_DATE, "Nascimento: 0000-01-01; nasceu em 12/10-2000"),
        (Entity.BIRTH_DATE, "Nascimento: 01/01/20001; nasceu em 01/01/2000/12"),
        (Entity.AGE, "Garantia de 10 anos; idade: 131; idade: -2; idade: 1,5"),
        (Entity.AGE, "Paciente Ana. Garantia de 10 anos; idade: 12 meses"),
        (Entity.AGE, "Paciente Ana, comeu 2 anos seguidos no local."),
        (Entity.RG, "Pedido: 12.345.678-X; RG: 123; RG: 123456789012345; RG: 12345678-Z"),
        (Entity.RG, "Larg 12345678; RG: 123.456.789-09; RG: 12345-1234567890123"),
        (Entity.BANK_AGENCY, "Protocolo 1234; Agência: 123456; Ag.: 1234-X9; agência: 1234-88"),
        (Entity.BANK_ACCOUNT, "A conta de luz 12345; conta: 123; conta: 12345678901234567890123"),
        (Entity.BANK_ACCOUNT, "O cliente conta 12345 histórias. A conta 12345 é um pedido."),
        (Entity.BANK_ACCOUNT, "Conta: 12345-67/890; Conta: R$ 12345; Conta: 12345 reais"),
    ],
)
def test_contextual_near_misses(entity: Entity, text: str) -> None:
    assert detect(text, entities=[entity]) == []


def test_context_wins_over_inferred_numbers_and_street_names() -> None:
    # The labelled RG and account each also satisfy the eight-digit CEP shape.
    # The address owns its CEP and its street's person-like name, while the
    # neighbouring standalone CEP, explicit CPF and patient survive.
    text = (
        "RG: 12345678; Conta: 87654321; Rua Ana da Cunha, 91, CEP 98765-432; "
        "CEP: 12345-678; CPF: 123.456.789-09; Paciente: Rosa; Idade: 31"
    )
    assert [(f.entity, f.value) for f in detect(text)] == [
        (Entity.RG, "12345678"),
        (Entity.BANK_ACCOUNT, "87654321"),
        (Entity.ADDRESS, "Rua Ana da Cunha, 91, CEP 98765-432"),
        (Entity.CEP, "12345-678"),
        (Entity.CPF, "123.456.789-09"),
        (Entity.NAME, "Rosa"),
        (Entity.AGE, "31"),
    ]
    assert [f.value for f in detect(text, entities=[Entity.CEP]) if "-" in f.value] == [
        "98765-432",
        "12345-678",
    ]


def test_birth_date_does_not_fall_back_to_cep_for_a_malformed_calendar_date() -> None:
    assert detect("Nascimento: 29/02/1900; nasceu em 2004-02-30") == []


def test_address_does_not_swallow_zero_postcode_or_a_labelled_phone() -> None:
    # All-zero CEP is a placeholder. The Anatel phone contains an allowed DDD
    # and mobile prefix; it must remain a separately labelled finding.
    assert [
        (f.entity, f.value)
        for f in detect("Rua das Brumas, 12, CEP 00000-000; Telefone +55 (11) 98765-4321")
    ] == [(Entity.ADDRESS, "Rua das Brumas, 12"), (Entity.PHONE, "+55 (11) 98765-4321")]


def test_contextual_long_near_matches() -> None:
    text = (
        "Nome: "
        + "A" * 20000
        + "; Rua "
        + "da " * 7000
        + "; RG: "
        + "9 " * 12000
        + "; Agência: "
        + "9" * 20000
        + "; Nascimento: "
        + "9" * 20000
        + "; idade: "
        + "9" * 20000
        + "; Cliente: Luísa."
    )
    started = perf_counter() if os.environ.get("VELADO_BENCHMARK") else None
    entities = [
        Entity.NAME,
        Entity.ADDRESS,
        Entity.RG,
        Entity.BANK_AGENCY,
        Entity.BIRTH_DATE,
        Entity.AGE,
    ]
    assert [(f.entity, f.value) for f in detect(text, entities=entities)] == [
        (Entity.NAME, "Luísa")
    ]
    if started is not None:
        assert perf_counter() - started < 5
