"""Candidate formats without numeric check-digit logic."""

import re
from collections.abc import Iterator
from ipaddress import IPv4Address, IPv6Address

from ._types import Entity

GAP = r"(?: ?[./-] ?| ?)"
DROP_SEPARATORS = str.maketrans("", "", " ./-")


def _spaced(character: str, length: int) -> str:
    return " ?".join([character] * length)


_ALNUM = "[A-Za-z0-9]"
_ALPHA = "[A-Za-z]"
_DIGIT = "[0-9]"
_HEX = "[A-Fa-f0-9]"
_CNPJ = re.compile(r"(?<!\w)" + GAP.join([_ALNUM] * 12 + [_DIGIT] * 2) + r"(?!\w|[./-][0-9])")

# Banco Central DICT and RFC 9562 §§4.1, 5.4: UUID layout, version and variant.
# https://www.bcb.gov.br/content/estabilidadefinanceira/pix/API-DICT.html
# https://www.rfc-editor.org/rfc/rfc9562.html#section-5.4
_EVP = re.compile(
    r"(?<![\w-])"
    + r" ?- ?".join(
        (
            _spaced(_HEX, 8),
            _spaced(_HEX, 4),
            "4 ?" + _spaced(_HEX, 3),
            "[89ABab] ?" + _spaced(_HEX, 3),
            _spaced(_HEX, 12),
        )
    )
    + r"(?![\w-])"
)

# CONTRAN 969/2022, Annex I, and DetranRS: LLLNNNN and LLLNLNN shapes.
# https://www.detran.rs.gov.br/veiculos/servicos/944
_PLATE = re.compile(
    r"(?<!\w)"
    + _spaced(_ALPHA, 3)
    + GAP
    + _DIGIT
    + rf" ?{_ALNUM} ?"
    + _spaced(_DIGIT, 2)
    + r"(?!\w)"
)

# RFC 5321 §§4.1.2 and 4.5.3.1: ASCII dot-atoms, quoted strings,
# SMTP address literals and length limits. Require a dotted DNS name in prose.
# https://www.rfc-editor.org/rfc/rfc5321.html#section-4.1.2
_ATEXT = r"\-A-Za-z0-9!#$%&'*+/=?^_{}|" + chr(96) + r"~."
_EMAIL = re.compile(
    rf"(?<![\w@{_ATEXT}])"
    rf'(?P<local>[{_ATEXT}]{{1,64}}|"(?:[\x20-\x21\x23-\x5b\x5d-\x7e]|\\[\x20-\x7e]){{0,62}}")'
    r"@(?P<domain>[A-Za-z0-9.-]{1,253}|\[(?:[Ii][Pp][Vv]6:)?[0-9a-fA-F:.]{2,45}\])"
    r"(?![^\W_]|@)"
)
_DOMAIN_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def _email_value(local: str, domain: str) -> str | None:
    if len(local) + len(domain) > 253 or len(local) > 64:
        return None
    if not local.startswith('"') and (
        local.startswith(".") or local.endswith(".") or ".." in local
    ):
        return None
    if domain.startswith("["):
        literal = domain[1:-1].lower()
        try:
            if literal.startswith("ipv6:"):
                IPv6Address(literal[5:])
            else:
                IPv4Address(literal)
        except ValueError:
            return None
    else:
        labels = domain.split(".")
        if len(labels) < 2 or not all(_DOMAIN_LABEL.fullmatch(label) for label in labels):
            return None
        if not any(char.isalpha() for char in labels[-1]):
            return None
    return f"{local}@{domain.lower()}"


# RFC 4291 §2.2 and RFC 3986 §3.2.2, using the standard library parsers.
# https://www.rfc-editor.org/rfc/rfc4291.html#section-2.2
# https://www.rfc-editor.org/rfc/rfc3986.html#section-3.2.2
_IPV4 = re.compile(r"(?<![\w.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?!\w|\.\w)")
_IPV6 = re.compile(
    r"(?:(?<![\w:.])|(?<=\.\.\.)|(?<=(?i:\bip:))|(?<=(?i:\bipv6:)))"
    r"[0-9A-Fa-f:][0-9A-Fa-f:.]{1,44}(?:(?=\.\.\.)|(?![\w:%]|\.[\w.]))"
)


# ANATEL Relação dos Códigos Nacionais and Resolução 749/2022 arts. 10 to 12.
# https://www.anatel.gov.br/Portal/verificaDocumentos/documento.asp?numeroPublicacao=141766
# https://informacoes.anatel.gov.br/legislacao/resolucoes/2022/1641-resolucao-749
_DDDS = frozenset(
    "11 12 13 14 15 16 17 18 19 21 22 24 27 28 31 32 33 34 35 37 38 "
    "41 42 43 44 45 46 47 48 49 51 53 54 55 61 62 63 64 65 66 67 68 69 "
    "71 73 74 75 77 79 81 82 83 84 85 86 87 88 89 91 92 93 94 95 96 97 98 99".split()
)
# Numbers are often written with the national trunk prefix, as in (011).
_PAREN_DDD = r"\( ?(?:0 ?)?[0-9] ?[0-9] ?\)"
# The leading subscriber digit fixes its length. Otherwise a landline could
# consume a separate single-digit quantity as a ninth subscriber digit.
_PHONE = re.compile(
    rf"(?:(?<![\w+])\+ ?5 ?5{GAP}(?:{_PAREN_DDD}|[0-9] ?[0-9])|(?<![0-9+]){_PAREN_DDD})"
    rf"{GAP}(?:[23456](?:{GAP}[0-9]){{7}}|[789](?:{GAP}[0-9]){{8}})"
    r"(?!\w|[.-][0-9])"
)
_EXPLICIT_PREFIX = re.compile(r"\+ ?(?:[0-9](?: ?[0-9]){0,2} ?)?$")
_NON_DIGIT = re.compile("[^0-9]")


def phone_value(digits: str) -> str | None:
    if len(digits) in (12, 13):
        if not digits.startswith("55"):
            return None
        digits = digits[2:]
    if digits[:2] in _DDDS and (
        (len(digits) == 10 and digits[2] in "23456")
        or (len(digits) == 11 and digits[2] in "789" and digits[2:5] != "700")
    ):
        return "+55" + digits
    return None


# Common payment card network prefixes and PAN sizes. See Braintree's
# card-type table and Worldpay's test cases (including 13-digit Visa).
# https://github.com/braintree/credit-card-type/blob/main/src/lib/card-types.ts
# https://docs.worldpay.com/access/products/card-payments/v5/testing
_IIN_RANGES: tuple[tuple[tuple[int, ...], tuple[tuple[int, int], ...]], ...] = (
    ((13, 16, 18, 19), ((4, 4),)),
    ((16,), ((51, 55), (2221, 2720))),
    ((15,), ((34, 34), (37, 37))),
    ((14, 16, 19), ((300, 305), (36, 36), (38, 39))),
    ((16, 19), ((6011, 6011), (644, 649), (65, 65), (622126, 622925))),
    ((15,), ((1800, 1800), (2131, 2131))),
    ((16, 17, 18, 19), ((3528, 3589),)),
    (
        (16,),
        (
            (504175, 504175),
            (506699, 506778),
            (509000, 509999),
            (627780, 627780),
            (636297, 636297),
            (636368, 636368),
            (606282, 606282),
            (637095, 637095),
            (63737423, 63737423),
            (63743358, 63743358),
            (637568, 637568),
            (637599, 637599),
            (637609, 637609),
            (637612, 637612),
        ),
    ),
    ((14, 15, 16, 17, 18, 19), ((62, 62), (810, 810), (8110, 8171))),
    ((12, 13, 14, 15, 16, 17, 18, 19), ((50, 50), (56, 59), (63, 63), (67, 67))),
)
_IIN_BY_LENGTH = {
    length: [
        (len(str(low)), low, high)
        for sizes, ranges in _IIN_RANGES
        if length in sizes
        for low, high in ranges
    ]
    for length in range(12, 20)
}


def card_prefix(value: str) -> bool:
    return any(low <= int(value[:width]) <= high for width, low, high in _IIN_BY_LENGTH[len(value)])


# FEBRABAN Cobrança, Anexo V §2.3.2/4. Code 988 identifies an institution
# with an eight-digit ISPB only, so field 5 starts with six padding zeroes.
# https://cmsarquivos.febraban.org.br/Arquivos/documentos/PDF/Conven%C3%A7%C3%A3o%20da%20Cobran%C3%A7a%20-%2005_02_2021_f.pdf
# FEBRABAN Arrecadação layout v8, §5, specifies the 48-digit line header.
# https://portal.febraban.org.br/pagina/3425/33/pt-br/layout-febraban
def boleto_shape(value: str) -> bool:
    if len(value) == 48:
        return value[0] == "8" and value[1] in "12345679" and value[2] in "6789"
    if value.startswith("988"):
        return value[3] == "0" and value[33:39] == "000000"
    return not value.startswith("000") and value[3] == "9"


def cnpj_candidates(text: str) -> Iterator[tuple[int, int, str]]:
    # Match from every viable token boundary. A speculative spaced match must
    # not consume a subsequent compact or conventionally formatted CNPJ.
    for start in _WORD_STARTS.finditer(text):
        match = _CNPJ.match(text, start.start())
        if match:
            value = match[0].translate(DROP_SEPARATORS).upper()
            if not value.isdecimal():
                yield match.start(), match.end(), value


_WORD_STARTS = re.compile(r"(?<!\w)[A-Za-z0-9]")


def has_explicit_country(text: str, start: int) -> bool:
    return _EXPLICIT_PREFIX.search(text, max(0, start - 8), start) is not None


def formatted_candidates(
    text: str,
    entities: frozenset[Entity],
) -> Iterator[tuple[int, int, Entity, str]]:
    if Entity.PHONE in entities:
        for match in _PHONE.finditer(text):
            if match[0].startswith("(") and has_explicit_country(text, match.start()):
                continue
            digits = _NON_DIGIT.sub("", match[0])
            if match[0].startswith("+"):
                digits = digits[2:]
            value = phone_value(digits.removeprefix("0"))
            if value is not None:
                yield match.start(), match.end(), Entity.PHONE, value
    if Entity.PLATE in entities:
        for match in _PLATE.finditer(text):
            value = match[0].translate(DROP_SEPARATORS).upper()
            yield match.start(), match.end(), Entity.PLATE, value
    if Entity.PIX_EVP in entities:
        for match in _EVP.finditer(text):
            yield match.start(), match.end(), Entity.PIX_EVP, match[0].replace(" ", "").lower()
    if Entity.EMAIL in entities:
        for match in _EMAIL.finditer(text):
            # Sentence punctuation may touch the address: "a@example.com...",
            # "...a@example.com" and the emphasis "_a@example.com_".
            domain = match["domain"].partition("...")[0].rstrip(".-")
            local = match["local"]
            if not local.startswith('"'):
                local = local.rpartition("...")[2].lstrip(".")
                if text.startswith("_", match.end()):
                    local = local.lstrip("_")
            value = _email_value(local, domain) if local else None
            if value is not None:
                start = match.end("local") - len(local)
                yield start, match.start("domain") + len(domain), Entity.EMAIL, value
    if Entity.IPV4 in entities:
        for match in _IPV4.finditer(text):
            try:
                ipv4 = IPv4Address(match[0])
            except ValueError:
                continue
            yield match.start(), match.end(), Entity.IPV4, str(ipv4)
    if Entity.IPV6 in entities:
        for match in _IPV6.finditer(text):
            raw = match[0].partition("...")[0].rstrip(".")
            if raw.count(":") < 2:
                continue
            try:
                ipv6 = IPv6Address(raw)
            except ValueError:
                continue
            # RFC 5952 §5 recommends mixed notation for IPv4-mapped addresses.
            # Explicit formatting also keeps the output stable across Python releases.
            mapped = ipv6.ipv4_mapped
            value = f"::ffff:{mapped}" if mapped is not None else ipv6.compressed
            yield match.start(), match.start() + len(raw), Entity.IPV6, value
