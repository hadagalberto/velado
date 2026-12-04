"""Independently calculate check digits of generated values."""

import re
from collections.abc import Callable, Sequence

import pytest

from velado import Entity, SessionVault, pseudonymize


def _weighted11(text: str) -> int:
    weights = (2, 3, 4, 5, 6, 7, 8, 9)
    residue = sum((ord(char) - ord("0")) * weights[i % 8] for i, char in enumerate(text[::-1])) % 11
    return (11 - residue) % 10 if residue else 0


def _luhn(text: str) -> int:
    # Alternating decimal digit sums, starting with the digit before the DV.
    return (
        -sum(
            sum(map(int, str(int(char) * factor)))
            for char, factor in zip(text[::-1], (2, 1) * len(text), strict=False)
        )
        % 10
    )


def _cnpj(text: str) -> bool:
    # Receita Federal IN 2229/2024 Annex XV uses ASCII offsets, including letters.
    # https://normas.receita.fazenda.gov.br/sijut2consulta/anexoOutros.action?idArquivoBinario=76195
    return int(text[-2]) == _weighted11(text[:-2]) and int(text[-1]) == _weighted11(text[:-1])


def _cnh(text: str) -> bool:
    # The independent implementation enumerates the same descending and ascending weights.
    # https://gist.github.com/felipecwb/f32f70bf05bdf1ec5663
    base = list(map(int, text[:9]))
    first = sum(base[i] * (9 - i) for i in range(9)) % 11
    second = sum(base[i] * (1 + i) for i in range(9)) % 11
    return first % 10 == int(text[9]) and (
        0 if second == 10 else second - 2 * (first == 10)
    ) == int(text[10])


def _titulo(text: str) -> bool:
    # IMPA/OBMEP gives both stages and the SP/MG special cases.
    # https://clubes.obmep.org.br/blog/a-matematica-nos-documentos-titulo-de-eleitor/
    a, b, c, d, e, f, g, h, u, v, x, y = map(int, text.zfill(12))
    first = (2 * a + 3 * b + 4 * c + 5 * d + 6 * e + 7 * f + 8 * g + 9 * h) % 11
    second = (7 * u + 8 * v + 9 * x) % 11
    expected = [1 if i == 0 and u == 0 and v in (1, 2) else i % 10 for i in (first, second)]
    return 1 <= 10 * u + v <= 28 and [x, y] == expected


def _cns(text: str) -> bool:
    # ANS SIB, section 4. All valid forms sum to zero modulo 11. Definitive
    # values additionally restrict the suffix to 000D or the exceptional 0018.
    # https://www.gov.br/ans/pt-br/centrais-de-conteudo/manuais-do-portal-operadoras/sib-manual-de-instalacao-historico-de-versao-e-outros-arquivos/manual/algoritmos-do-aplicativo-de-carga
    shape = bool(re.fullmatch(r"[789][0-9]{14}|[12][0-9]{10}(?:000[0-9]|0018)", text))
    return shape and sum(i * int(digit) for i, digit in enumerate(text[::-1], 1)) % 11 == 0


def _barcode(text: str) -> bool:
    # CAIXA SIGCB Annexes I/V and FEBRABAN arrecadação layout v8 §5.
    # Reassemble the fields to verify general and block check digits separately.
    # https://www.caixa.gov.br/Downloads/cobranca-caixa/ESP_COD_BARRAS_SIGCB_COBRANCA_CAIXA.pdf
    # https://portal.febraban.org.br/pagina/3425/33/pt-br/layout-febraban
    chunks: Sequence[str]
    if len(text) == 47:
        chunks = (text[:10], text[10:21], text[21:32])
        body = text[:4] + text[33:] + text[4:9] + text[10:20] + text[21:31]
        general = _weighted11(body) or 1
        check = _luhn
        actual = text[32]
    else:
        chunks = [text[i : i + 12] for i in (0, 12, 24, 36)]
        check = _luhn if text[2] in "67" else _weighted11
        body = "".join(chunk[:-1] for chunk in chunks)
        general = check(body[:3] + body[4:])
        actual = text[3]
    return general == int(actual) and all(check(chunk[:-1]) == int(chunk[-1]) for chunk in chunks)


@pytest.mark.parametrize(
    ("entity", "label", "original", "oracle"),
    [
        (Entity.CNPJ, "CNPJ ", "12ABC34501DE35", _cnpj),
        (Entity.CNPJ, "CNPJ ", "12345678000195", _cnpj),
        (Entity.CNH, "CNH ", "00000001801", _cnh),
        (Entity.TITULO_ELEITOR, "Título de eleitor ", "000000140116", _titulo),
        (Entity.TITULO_ELEITOR, "Título de eleitor ", "140116", _titulo),
        # PIS and RENAVAM synthetic weighted sum 16 yields a DV of 6.
        # https://brazilian-utils.com.br/pt-br/utils/pis/
        (Entity.PIS, "PIS ", "00000001236", lambda x: int(x[-1]) == _weighted11(x[:-1])),
        (Entity.RENAVAM, "RENAVAM ", "000001236", lambda x: int(x[-1]) == _weighted11(x[:-1])),
        (Entity.CNS, "CNS ", "100000000060018", _cns),
        (Entity.CNS, "CNS ", "700000000000005", _cns),
        # Worldpay's sandbox documentation has known-valid test PANs.
        # https://docs.worldpay.com/access/products/card-payments/v5/testing
        (Entity.CREDIT_CARD, "PAN ", "4242424242424242", lambda x: int(x[-1]) == _luhn(x[:-1])),
        (Entity.BOLETO, "Boleto ", "10490055057722213334877777777713432420000032112", _barcode),
        (Entity.BOLETO, "Boleto ", "98800000060000000000000000000000400000012345678", _barcode),
        (Entity.BOLETO, "Convênio ", "826200002150048200974128322015409822901086059408", _barcode),
        (Entity.BOLETO, "Convênio ", "828900002159048200974127322015409821901086059403", _barcode),
    ],
)
def test_generated_and_known_check_digits(
    entity: Entity, label: str, original: str, oracle: Callable[[str], bool]
) -> None:
    assert oracle(original)
    assert not oracle(original[:-1] + str((int(original[-1]) + 1) % 10))
    for seed in range(10):
        vault = SessionVault(key=seed.to_bytes(32))
        rendered = pseudonymize(label + original, vault, entities=[entity], default="surrogate")
        assert rendered.startswith(label)
        value = re.sub(r"[^0-9A-Z]", "", rendered[len(label) :])
        assert value != original and oracle(value)
