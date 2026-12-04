"""Check digits for structurally recognized ASCII identifiers."""

from collections.abc import Callable, Iterable

from ._types import Entity


def _weighted(value: str, weights: Iterable[int]) -> int:
    return sum((ord(char) - 48) * weight for char, weight in zip(value, weights, strict=True))


def _cyclic_mod11_digit(value: str) -> int:
    weights = (2 + index % 8 for index in range(len(value)))
    return _mod11_digit(_weighted(value[::-1], weights) % 11)


def _mod11_digit(remainder: int) -> int:
    return 0 if remainder < 2 else 11 - remainder


# Tesouro Nacional, Protocolo de Arrecadação da GRU, section IV.
# https://cdn.tesouro.gov.br/sistemas-internos/apex/producao/sistemas/thot/arquivos/publicacoes/31906_1049829/Protocolo_arrecadacao_GRU.pdf
def cpf_digit(base: str) -> int:
    return _mod11_digit(_weighted(base, range(len(base) + 1, 1, -1)) % 11)


def cpf(value: str) -> bool:
    return all(int(value[end]) == cpf_digit(value[:end]) for end in (9, 10))


# IN RFB 2.229/2024 Annex XV: ordinal values are ASCII minus 48 for both
# formats. Only the final two characters are restricted to decimal digits.
# https://normas.receita.fazenda.gov.br/sijut2consulta/anexoOutros.action?idArquivoBinario=76195
def cnpj(value: str) -> bool:
    return all(int(value[end]) == _cyclic_mod11_digit(value[:end]) for end in (12, 13))


# CONTRAN 886/2021, art. 4 I specifies the nine digits and two DVs.
# https://www.gov.br/transportes/pt-br/assuntos/transito/conteudo-contran/resolucoes/Resolucao8862021.pdf
# The published resolution omits the weights and special case. Public
# implementations use descending/ascending weights and subtract 2 from the
# second remainder when the first is 10, but they handle that case differently:
# https://gist.github.com/felipecwb/f32f70bf05bdf1ec5663 (no wrap, so remainders
# 0 and 1 leave the base without any DV) and
# https://github.com/alvarofpp/validate-docbr/blob/main/validate_docbr/CNH.py
# (adds 11 when negative, then maps 10 to 0). Accept either in that case.
def _cnh_remainders(base: str) -> tuple[int, int]:
    return _weighted(base, range(9, 0, -1)) % 11, _weighted(base, range(1, 10)) % 11


def cnh_digits(base: str) -> tuple[int, int] | None:
    """Return the DVs of a base on which the public variants agree."""
    first, second = _cnh_remainders(base)
    return None if first == 10 else (first, 0 if second == 10 else second)


def cnh(value: str) -> bool:
    first, second = _cnh_remainders(value[:9])
    actual = (int(value[9]), int(value[10]))
    if first < 10:
        return actual == (first, 0 if second == 10 else second)
    wrapped = (second - 2) % 11
    variants = {0 if second == 10 else second - 2, 0 if wrapped == 10 else wrapped}
    return actual[0] == 0 and actual[1] in variants


# DENATRAN Portaria 27/2013 art. 1 §1: módulo 11, peso 9, for RENAVAM.
# https://www.gov.br/transportes/pt-br/assuntos/transito/arquivos-senatran/portarias/2013/portaria0272013.pdf
# Dataprev SIPREV RV_03 specifies the PIS/PASEP/NIT shape and rejects repdigits.
# https://www.gov.br/previdencia/pt-br/outros/imagens/2015/07/rgrva_RegrasValidacao.pdf
# The public weights for PIS/PASEP/NIS/NIT are documented by Brazilian Utils.
# https://brazilian-utils.com.br/pt-br/utils/pis/
# Ten base positions give the same descending cyclic weights for both.
def pis_renavam(value: str) -> bool:
    return int(value[-1]) == _cyclic_mod11_digit(value[:-1])


# TSE Res. 23.659/2021 art. 36: sequence, UF codes 01 to 28 and chained DVs.
# https://www.tse.jus.br/legislacao/codigo-eleitoral/normas-editadas-pelo-tse/resolucao-no-23-659-de-26-de-outubro-de-2021
# IMPA/OBMEP gives the weights and the zero-residue rule in SP and MG.
# https://clubes.obmep.org.br/blog/a-matematica-nos-documentos-titulo-de-eleitor/
def titulo_digits(base: str) -> str:
    uf = base[8:10]
    special_uf = uf in {"01", "02"}
    first = _weighted(base[:8], range(2, 10)) % 11
    first_digit = 1 if special_uf and first == 0 else first % 10
    second = _weighted(f"{uf}{first_digit}", (7, 8, 9)) % 11
    second_digit = 1 if special_uf and second == 0 else second % 10
    return f"{first_digit}{second_digit}"


def titulo(value: str) -> bool:
    return value[-2:] == titulo_digits(value[:10])


# ANS SIB, Algoritmos do Aplicativo de Carga §4 (CNS), and FAQ CNS §§12 to 14.
# https://www.gov.br/ans/pt-br/centrais-de-conteudo/manuais-do-portal-operadoras/sib-manual-de-instalacao-historico-de-versao-e-outros-arquivos/manual/algoritmos-do-aplicativo-de-carga
# https://www.gov.br/ans/pt-br/centrais-de-conteudo/faq-cns-pdf
def cns_suffix(base: str) -> str:
    digit = -_weighted(base, range(15, 15 - len(base), -1)) % 11
    if len(base) == 14:
        return str(digit)
    return "0018" if digit == 10 else f"000{digit}"


def cns(value: str) -> bool:
    end = 14 if value[0] in "789" else 11
    return value[end:] == cns_suffix(value[:end])


# Luhn / ISO/IEC 7812-1 for PANs, also the FEBRABAN módulo 10 DAC.
# https://www.iso.org/standard/70484.html
def _mod10_digit(value: str) -> int:
    products = (int(char) * (2 - index % 2) for index, char in enumerate(reversed(value)))
    return -sum(product - 9 if product > 9 else product for product in products) % 10


def credit_card(value: str) -> bool:
    return int(value[-1]) == _mod10_digit(value[:-1])


# CAIXA SIGCB, Annex I (general DV) and Annex V (numeric line).
# https://www.caixa.gov.br/Downloads/cobranca-caixa/ESP_COD_BARRAS_SIGCB_COBRANCA_CAIXA.pdf
def _cobranca(value: str) -> bool:
    blocks = (value[:10], value[10:21], value[21:32])
    if any(int(block[-1]) != _mod10_digit(block[:-1]) for block in blocks):
        return False
    # Reconstruct the 44-position barcode, omitting its general check digit.
    payload = value[:4] + value[33:] + value[4:9] + value[10:20] + value[21:31]
    expected = _cyclic_mod11_digit(payload) or 1
    return int(value[32]) == expected


# FEBRABAN arrecadação layout v8, §§3E, 5, 7 to 10: four block DACs
# and one general DAC. Reference digits 6/7 select mod 10, 8/9 mod 11.
# https://portal.febraban.org.br/pagina/3425/33/pt-br/layout-febraban
def _arrecadacao(value: str, check_digit: Callable[[str], int]) -> bool:
    blocks = [value[index : index + 12] for index in range(0, 48, 12)]
    if any(int(block[-1]) != check_digit(block[:-1]) for block in blocks):
        return False
    barcode = "".join(block[:-1] for block in blocks)
    return int(barcode[3]) == check_digit(barcode[:3] + barcode[4:])


def boleto(value: str) -> bool:
    if len(value) == 47:
        return _cobranca(value)
    check_digit = _mod10_digit if value[2] in "67" else _cyclic_mod11_digit
    return _arrecadacao(value, check_digit)


def boleto_from_barcode(barcode: str, *, collection: bool) -> str:
    """Encode the fields and check digits from a 44-character barcode template."""
    if collection:
        check_digit = _mod10_digit if barcode[2] in "67" else _cyclic_mod11_digit
        barcode = barcode[:3] + str(check_digit(barcode[:3] + barcode[4:])) + barcode[4:]
        fields = (barcode[index : index + 11] for index in range(0, 44, 11))
        return "".join(field + str(check_digit(field)) for field in fields)
    general = _cyclic_mod11_digit(barcode[:4] + barcode[5:]) or 1
    blocks = (barcode[:4] + barcode[19:24], barcode[24:34], barcode[34:])
    return (
        "".join(block + str(_mod10_digit(block)) for block in blocks) + str(general) + barcode[5:19]
    )


CHECKSUMS = {
    Entity.CPF: cpf,
    Entity.CNPJ: cnpj,
    Entity.CNH: cnh,
    Entity.PIS: pis_renavam,
    Entity.TITULO_ELEITOR: titulo,
    Entity.RENAVAM: pis_renavam,
    Entity.CNS: cns,
    Entity.CREDIT_CARD: credit_card,
    Entity.BOLETO: boleto,
}
