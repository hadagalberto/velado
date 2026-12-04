import os
from time import perf_counter

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from velado import Entity, Finding, Span, detect, normalize

CPF = "12345678909"
# CAIXA SIGCB, Annex V, example of the five fields (p. 35).
# https://www.caixa.gov.br/Downloads/cobranca-caixa/ESP_COD_BARRAS_SIGCB_COBRANCA_CAIXA.pdf
COBRANCA = "10490.05505 77222.133348 77777.777713 4 32420000032112"
COBRANCA_DIGITS = "10490055057722213334877777777713432420000032112"
# FEBRABAN layout v8 §§3E, 5, 7 to 10. Synthetic blocks have modulo 10 sums
# 20, 42, 48, 42 or modulo 11 sums 156, 158, 153, 217. General sums
# excluding the general DV are 138 and 717, yielding general DVs 2 and 9.
# https://portal.febraban.org.br/pagina/3425/33/pt-br/layout-febraban
ARRECADACAO_10 = "82620000215-0 04820097412-8 32201540982-2 90108605940-8"
ARRECADACAO_11 = "82890000215-9 04820097412-7 32201540982-1 90108605940-3"


@pytest.mark.parametrize(
    ("entity", "display", "canonical"),
    [
        # ENEM 2009, question 158: 210 leaves 1; the second sum leaves 2.
        # https://download.inep.gov.br/educacao_basica/enem/provas/2009/dia2_caderno5_amarelo.pdf
        (Entity.CPF, "123.456.789-09", CPF),
        # RFB IN 2229/2024 Annex XV: numeric synthetic sums leave 2 and 6;
        # the alphanumeric example has ASCII-minus-48 DVs 35.
        # https://normas.receita.fazenda.gov.br/sijut2consulta/anexoOutros.action?idArquivoBinario=76195
        (Entity.CNPJ, "12.345.678/0001-95", "12345678000195"),
        (Entity.CNPJ, "１２.aBc.٣٤٥ / 01dE−35", "12ABC34501DE35"),
        (Entity.CNPJ, "12 a B c 3 4 5 0 1 D e 3 5", "12ABC34501DE35"),
        (Entity.CNPJ, "12abc34501de35", "12ABC34501DE35"),
        # CONTRAN 886/2021 art. 4 gives the structure. For synthetic bases
        # 000000005 and 000000018 the weighted residues are (5, 1) and (10, 3).
        # https://gist.github.com/felipecwb/f32f70bf05bdf1ec5663
        (Entity.CNH, "000000005-51", "00000000551"),
        (Entity.CNH, "00000001801", "00000001801"),
        # Brazilian Utils documents the weights; the synthetic 1234567890
        # scores 231 (DV 0), and 0000000123 scores 16 (DV 6).
        # https://brazilian-utils.com.br/pt-br/utils/pis/
        (Entity.PIS, "123.45678.90-0", "12345678900"),
        (Entity.PIS, "00000001236", "00000001236"),
        # TSE 23.659/2021 art. 36 and IMPA/OBMEP: for sequence 14 the sum is
        # 44, mapped to 1 in SP/MG. For sequence 9 in SP, 8+9*4=44 maps to 1.
        # https://clubes.obmep.org.br/blog/a-matematica-nos-documentos-titulo-de-eleitor/
        (Entity.TITULO_ELEITOR, "0000 0014 0116", "000000140116"),
        (Entity.TITULO_ELEITOR, "000000140213", "000000140213"),
        (Entity.TITULO_ELEITOR, "000000090141", "000000090141"),
        (Entity.TITULO_ELEITOR, "000000070281", "000000070281"),
        (Entity.TITULO_ELEITOR, "000000012895", "000000012895"),
        # DENATRAN 27/2013 §1: synthetic base 0000000123 scores 16.
        # https://www.gov.br/transportes/pt-br/assuntos/transito/arquivos-senatran/portarias/2013/portaria0272013.pdf
        (Entity.RENAVAM, "0000000123-6", "00000001236"),
        (Entity.RENAVAM, "00000123-6", "00000001236"),
        # ANS SIB, section 4, and ANS FAQ 12 to 14. The weighted prefix sums
        # are 15, 30 and 45. In the last case the 001 branch makes the sum 47.
        # https://www.gov.br/ans/pt-br/centrais-de-conteudo/manuais-do-portal-operadoras/sib-manual-de-instalacao-historico-de-versao-e-outros-arquivos/manual/algoritmos-do-aplicativo-de-carga
        (Entity.CNS, "100 0000 0000 0007", "100000000000007"),
        (Entity.CNS, "200000000000003", "200000000000003"),
        (Entity.CNS, "100000000060018", "100000000060018"),
        (Entity.CNS, "700000000000005", "700000000000005"),
        (Entity.CNS, "800000000000001", "800000000000001"),
        (Entity.CNS, "900000000000008", "900000000000008"),
        # Worldpay and Stripe sandbox cards, including Mastercard's 2-series.
        # https://docs.worldpay.com/access/products/card-payments/v5/testing
        # https://docs.stripe.com/testing#cards
        (Entity.CREDIT_CARD, "4242 4242 4242 4242", "4242424242424242"),
        (Entity.CREDIT_CARD, "2221000000000009", "2221000000000009"),
        (Entity.CREDIT_CARD, "5555555555554444", "5555555555554444"),
        (Entity.CREDIT_CARD, "3782-822463-10005", "378282246310005"),
        (Entity.CREDIT_CARD, "6011000400000000", "6011000400000000"),
        (Entity.CREDIT_CARD, "3528000700000000", "3528000700000000"),
        (Entity.CREDIT_CARD, "4911830000000", "4911830000000"),
        # Adyen sandbox cards exercise Brazilian IINs and PAN sizes up to 19.
        # https://docs.adyen.com/development-resources/test-cards-and-credentials/test-card-numbers
        (Entity.CREDIT_CARD, "5066 9911 1111 1118", "5066991111111118"),
        (Entity.CREDIT_CARD, "6062 8288 8866 6688", "6062828888666688"),
        (Entity.CREDIT_CARD, "8171 9999 0000 0000 021", "8171999900000000021"),
        (Entity.CREDIT_CARD, "3600 6666 3333 44", "36006666333344"),
        # RFC 9562 appendix A.3 supplies the synthetic v4 UUID.
        (
            Entity.PIX_EVP,
            "919108F7-52D1-4320-9BAC-F847DB4148A8",
            "919108f7-52d1-4320-9bac-f847db4148a8",
        ),
        # Correios specifies eight digits with a five-digit prefix.
        # https://www.correios.com.br/enviar/precisa-de-ajuda/guia-de-enderecamento/guia-de-enderecamento
        (Entity.CEP, "98 765‑432", "98765432"),
        (Entity.CEP, "98765432", "98765432"),
        # Synthetic DDD 11 and 99 numbers. ANATEL 749/2022 arts. 10 to 12.
        # https://informacoes.anatel.gov.br/legislacao/resolucoes/2022/1641-resolucao-749
        (Entity.PHONE, "+５５ (１١) ９８７６５－４３２１", "+5511987654321"),
        (Entity.PHONE, "(99) 2345-6789", "+559923456789"),
        (Entity.PHONE, "11 6 1 2 3\r\n4 5 6 7", "+551161234567"),
        (Entity.PHONE, "5511987654321", "+5511987654321"),
        # RFC 5321 §4.1.2 and RFC 2606 §3 (reserved example domains).
        (Entity.EMAIL, "User+tag@EXAMPLE.COM", "User+tag@example.com"),
        (Entity.EMAIL, '"two words"@Example.NET', '"two words"@example.net'),
        (Entity.EMAIL, "sample@[IPv6:2001:db8::1]", "sample@[ipv6:2001:db8::1]"),
        # RFC 5737, RFC 3849 and RFC 5952 §4 (documentation ranges and formatting).
        (Entity.IPV4, "192.0.2.42", "192.0.2.42"),
        (Entity.IPV6, "2001:0DB8:0:0:0:0:0:1", "2001:db8::1"),
        (Entity.IPV6, "::", "::"),
        (Entity.IPV6, "::ffff:c000:22a", "::ffff:192.0.2.42"),
        (Entity.IPV6, "::ffff:192.0.2.42", "::ffff:192.0.2.42"),
        # CONTRAN 969/2022 and DetranRS: LLLNNNN and LLLNLNN.
        # https://www.detran.rs.gov.br/veiculos/servicos/944
        (Entity.PLATE, "abc-1234", "ABC1234"),
        (Entity.PLATE, "ＡＢＣ 1ｄ23", "ABC1D23"),
        (Entity.BOLETO, COBRANCA, COBRANCA_DIGITS),
        # FEBRABAN Cobrança Anexo V §2.3.4, Situação 2. Synthetic ISPB and
        # free field. Modulo 10 sums 24/0/0 and general modulo 11 sum 260.
        # https://cmsarquivos.febraban.org.br/Arquivos/documentos/PDF/Conven%C3%A7%C3%A3o%20da%20Cobran%C3%A7a%20-%2005_02_2021_f.pdf
        (
            Entity.BOLETO,
            "98800.00006 00000.000000 00000.000000 4 00000012345678",
            "98800000060000000000000000000000400000012345678",
        ),
        (Entity.BOLETO, ARRECADACAO_10, "826200002150048200974128322015409822901086059408"),
        (Entity.BOLETO, ARRECADACAO_11, "828900002159048200974127322015409821901086059403"),
    ],
)
def test_known_valid(entity: Entity, display: str, canonical: str) -> None:
    prefix = "[📄 ã] «"
    text = prefix + display + "»."
    findings = detect(text, entities=[entity], report_invalid=False)
    assert findings == [
        Finding(
            len(prefix), len(prefix) + len(display), entity, display, canonical, 1.0, entity.value
        )
    ]
    assert findings[0].span == Span(len(prefix), len(prefix) + len(display))
    assert text[findings[0].start : findings[0].end] == display


# Each checksum failure changes an independently verified digit or breaks a
# reserved construction. The CNS 0026 suffix still passes the provisional sum.
@pytest.mark.parametrize(
    ("entity", "invalid"),
    [
        (Entity.CPF, "123.456.789-19"),
        (Entity.CPF, "12345678908"),
        (Entity.CPF, "11111111111"),
        (Entity.CNPJ, "12.345.678/0001-94"),
        (Entity.CNPJ, "12.ABC.345/01DE-45"),
        (Entity.CNPJ, "00000000000000"),
        (Entity.CNH, "00000001802"),
        (Entity.CNH, "00000000561"),
        (Entity.PIS, "12345678901"),
        (Entity.TITULO_ELEITOR, "000000140108"),
        (Entity.TITULO_ELEITOR, "000000090140"),
        (Entity.RENAVAM, "00000001237"),
        (Entity.CNS, "100000000060026"),
        (Entity.CNS, "700000000000006"),
        (Entity.CREDIT_CARD, "4242424242424241"),
        (Entity.BOLETO, "10490.05506 77222.133348 77777.777713 4 32420000032112"),
        (Entity.BOLETO, "10490.05505 77222.133349 77777.777713 4 32420000032112"),
        (Entity.BOLETO, "10490.05505 77222.133348 77777.777714 4 32420000032112"),
        (Entity.BOLETO, "10490.05505 77222.133348 77777.777713 5 32420000032112"),
        # A new valid first block DV cannot compensate for a changed general DV.
        (Entity.BOLETO, "82630000215-9 04820097412-8 32201540982-2 90108605940-8"),
        (Entity.BOLETO, "82890000215-9 04820097412-7 32201540982-1 90108605940-4"),
    ],
)
def test_checksum_failure_is_configurable(entity: Entity, invalid: str) -> None:
    findings = detect(invalid, entities=[entity], invalid_confidence=0.15)
    assert [(finding.value, finding.confidence) for finding in findings] == [(invalid, 0.15)]
    assert detect(invalid, entities=[entity], report_invalid=False) == []


@pytest.mark.parametrize(
    ("entity", "invalid"),
    [
        (Entity.CPF, "x123.456.789-09"),
        (Entity.CPF, "012345678909"),
        (Entity.CPF, "12345678909x"),
        (Entity.CPF, "¹2345678909"),
        (Entity.CNPJ, "12.ABC.345/01DE-3Z"),
        (Entity.TITULO_ELEITOR, "000000012992"),  # Correct DVs with unassigned UF 29.
        (Entity.CNS, "300000000000010"),
        (Entity.CREDIT_CARD, "9000000000000001"),  # Luhn passes, IIN is unsupported.
        (Entity.CREDIT_CARD, "3400000000000000"),  # Luhn passes, Amex length is 15.
        (Entity.PIX_EVP, "919108f7-52d1-5320-9bac-f847db4148a8"),
        (Entity.PIX_EVP, "919108f7-52d1-4320-7bac-f847db4148a8"),
        (Entity.CEP, "987654321"),
        (Entity.PHONE, "+55 (20) 98765-4321"),  # DDD 20 is unassigned.
        (Entity.PHONE, "+54 (11) 98765-4321"),
        (Entity.PHONE, "(11) 19876-5432"),
        (Entity.PHONE, "(11) 9876-5432"),
        (Entity.EMAIL, "a..b@example.com"),
        (Entity.EMAIL, "sample@-example.com"),
        (Entity.EMAIL, "sample@example.com..net"),
        (Entity.EMAIL, "x" * 65 + "@example.com"),
        (Entity.EMAIL, '"two words"@-example.net'),
        (Entity.EMAIL, "sample@[IPv6:2001:::1]"),
        (Entity.EMAIL, "sample@" + ("a" * 61 + ".") * 3 + "a" * 60 + ".net"),
        (Entity.IPV4, "256.0.2.42"),
        (Entity.IPV4, "192.0.002.42"),
        (Entity.IPV4, "192.0.2.42.1"),
        (Entity.IPV6, "2001:db8:::42"),
        (Entity.IPV6, "2001:db8::42::1"),
        (Entity.IPV6, "2001:db8::42g"),
        (Entity.PLATE, "ABCD-1234"),
        (Entity.PLATE, "ABC1DD3"),
        (Entity.BOLETO, "0" * 48),
        # All four DVs are correct, but these violate Situação 2's bank,
        # currency, factor, or ISPB padding fields respectively.
        (Entity.BOLETO, "98700000080000000000000000000000600000012345678"),
        (Entity.BOLETO, "98890000070000000000000000000000100000012345678"),
        (Entity.BOLETO, "98800000060000000000000000000000900100012345678"),
        (Entity.BOLETO, "98800000060000000000000000000000100000912345678"),
    ],
)
def test_wrong_shape_is_not_a_checksum_failure(entity: Entity, invalid: str) -> None:
    assert detect(invalid, entities=[entity]) == []


def test_offsets_preserve_original_string_and_punctuation() -> None:
    original = "📄\u200bA\u00a0\r\n\ufeff９\u2060٢‑４／５。"
    normalized = normalize(original)
    assert normalized.text == "📄A 92-4/5。"
    assert normalized.offsets == (
        Span(0, 1),
        Span(2, 3),
        Span(3, 6),
        Span(7, 8),
        Span(9, 10),
        Span(10, 11),
        Span(11, 12),
        Span(12, 13),
        Span(13, 14),
        Span(14, 15),
    )
    span = normalized.original_span(3, 6)
    assert original[span.start : span.end] == "９\u2060٢‑"
    assert normalized.original_span(2, 2) == Span(3, 3)
    assert normalized.original_span(10, 10) == Span(15, 15)
    assert normalize("\u200b").original_span(0, 0) == Span(1, 1)
    with pytest.raises(ValueError):
        normalized.original_span(2, 11)


@pytest.mark.parametrize("start,end", [(-1, 3), (4, 3)])
def test_span_rejects_invalid_offsets(start: int, end: int) -> None:
    with pytest.raises(ValueError):
        Span(start, end)


@given(
    st.lists(
        st.sampled_from(["", " ", ". ", "/", "-", "\r\n", "\t\u200b"]), min_size=10, max_size=10
    ),
    st.lists(st.sampled_from([0x30, 0x660, 0x966, 0xFF10, 0x1D7CE]), min_size=11, max_size=11),
)
@settings(max_examples=75, deadline=None)
def test_cpf_noise_does_not_change_value(gaps: list[str], zeroes: list[int]) -> None:
    digits = [chr(base + int(digit)) for base, digit in zip(zeroes, CPF, strict=True)]
    display = "".join(digit + gap for digit, gap in zip(digits, [*gaps, ""], strict=True))
    findings = detect(f"«{display}»", entities=[Entity.CPF], report_invalid=False)
    assert [(f.start, f.end, f.value, f.normalized) for f in findings] == [
        (1, len(display) + 1, display, CPF)
    ]


def test_zero_width_characters_cannot_hide_a_cnpj() -> None:
    # RFB Annex XV example with extra punctuation, UAX #44 variation selectors,
    # a combining grapheme joiner, a soft hyphen and an embedded line break.
    display = "12/ A\u034fB\u00adC \r\n3\ufe0f4\U000e01005/0\u180b1\u180fDE-35"
    [finding] = detect(f"CNPJ {display}, evento sintético", entities=[Entity.CNPJ])
    assert (finding.value, finding.normalized) == (display, "12ABC34501DE35")


def test_full_scan_resolves_nested_candidates_and_keeps_adjacent_values() -> None:
    text = f"CPF: 123.456.789-09 123.456.789-09; boleto: {COBRANCA}; sample@EXAMPLE.COM."
    assert [(f.entity, f.normalized) for f in detect(text)] == [
        (Entity.CPF, CPF),
        (Entity.CPF, CPF),
        (Entity.BOLETO, COBRANCA_DIGITS),
        (Entity.EMAIL, "sample@example.com"),
    ]


def test_context_disambiguates_shared_check_digits_and_allows_short_title() -> None:
    # PIS and RENAVAM share the weighted modulus and can have the same result.
    assert {f.entity for f in detect("00000001236", report_invalid=False)} == {
        Entity.PIS,
        Entity.RENAVAM,
    }
    assert [
        (f.entity, f.normalized) for f in detect("NIS: 00000001236; Título eleitoral: 14 0116")
    ] == [
        (Entity.PIS, "00000001236"),
        (Entity.TITULO_ELEITOR, "000000140116"),
    ]


def test_spaced_plate_shape_does_not_swallow_a_labelled_numeric_identifier() -> None:
    # The CPF and old plate each satisfy their own grammar after formatting
    # is removed. The initial CPF label belongs outside the numeric span.
    text = "CPF 1 2 3 4 5 6 7 8 9 0 9; Placa A B C 1 2 3 4"
    assert [(f.entity, f.value, f.normalized) for f in detect(text)] == [
        (Entity.CPF, "1 2 3 4 5 6 7 8 9 0 9", CPF),
        (Entity.PLATE, "A B C 1 2 3 4", "ABC1234"),
    ]


def test_empty_input_and_entity_selection() -> None:
    assert detect("") == []
    assert detect(CPF, entities=[]) == []
    with pytest.raises(ValueError):
        detect(CPF, invalid_confidence=float("nan"))


def test_syntax_preserves_prose_boundaries() -> None:
    # RFC 5321 allows the mailbox inside prose quotes. RFC 3849 prefixes the
    # documentation IP. The Anatel fixed-line format ends before the quantity.
    text = 'Telefone (11) 2345-6789 1 vez, e-mail "a@example.net", IPv6:2001:db8::42.'
    assert [(f.entity, f.value) for f in detect(text)] == [
        (Entity.PHONE, "(11) 2345-6789"),
        (Entity.EMAIL, "a@example.net"),
        (Entity.IPV6, "2001:db8::42"),
    ]


def test_address_literal_ends_before_sentence_punctuation() -> None:
    # RFC 5321 §4.1.2 permits a bracketed IPv4 address literal.
    [finding] = detect("sample@[192.0.2.42].")
    assert (finding.entity, finding.value) == (Entity.EMAIL, "sample@[192.0.2.42]")


@pytest.mark.parametrize(
    "foreign", ["+1 (11) 98765-4321", "+54 (11) 98765-4321", "+351 (11) 98765-4321"]
)
def test_foreign_dial_code_blocks_brazilian_suffix(foreign: str) -> None:
    assert detect(foreign, entities=[Entity.PHONE]) == []


def test_ddd_table_matches_anatel() -> None:
    # Anatel, Relação dos Códigos Nacionais por Unidades da Federação, p. 2.
    # https://www.anatel.gov.br/Portal/verificaDocumentos/documento.asp?numeroPublicacao=141766
    assigned = (
        *range(11, 20),
        21,
        22,
        24,
        27,
        28,
        31,
        32,
        33,
        34,
        35,
        37,
        38,
        *range(41, 50),
        51,
        53,
        54,
        55,
        *range(61, 70),
        71,
        73,
        74,
        75,
        77,
        79,
        *range(81, 90),
        *range(91, 100),
    )
    assert (
        tuple(ddd for ddd in range(100) if detect(f"({ddd:02}) 2345-6789", entities=[Entity.PHONE]))
        == assigned
    )


def test_date_and_zero_placeholder_are_not_postcodes() -> None:
    assert detect("30/12/2025; 00000-000", entities=[Entity.CEP]) == []


def test_long_adversarial_near_matches() -> None:
    text = (
        "a." * 12_000
        + "@-example.com; "
        + ":" * 24_000
        + "; "
        + "9" * 24_000
        + "; "
        + ("A " * 12_000)
        + "!; "
        + "123"
        + " \u200b\t" * 12_000
        + "456.789-09"
    )
    started = perf_counter() if os.environ.get("VELADO_BENCHMARK") else None
    assert [(f.entity, f.normalized) for f in detect(text, report_invalid=False)] == [
        (Entity.CPF, CPF)
    ]
    if started is not None:
        assert perf_counter() - started < 5.0
